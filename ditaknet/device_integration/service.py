"""Runtime service: polling loop + optional TCP/UDP listeners."""

from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger

from ditaknet.device_integration import store
from ditaknet.device_integration.ingest import DeviceIntegrationError, ingest_raw
from ditaknet.device_integration.registry import adapter_registry
from ditaknet.resilience import create_background_task


class DeviceIntegrationService:
    def __init__(self) -> None:
        self._poll_task: asyncio.Task[Any] | None = None
        self._tcp_servers: dict[int, asyncio.Server] = {}
        self._udp_transports: dict[int, asyncio.DatagramTransport] = {}
        self._stopping = False

    async def start(self) -> None:
        self._stopping = False
        await self.reload_listeners()
        if self._poll_task is None or self._poll_task.done():
            self._poll_task = create_background_task(self._poll_loop(), name="device_integration_poll")
        logger.info("Device Integration Server started")

    async def stop(self) -> None:
        self._stopping = True
        if self._poll_task and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        self._poll_task = None
        await self._close_listeners()
        logger.info("Device Integration Server stopped")

    async def reload_listeners(self) -> None:
        await self._close_listeners()
        devices = await store.list_devices(include_disabled=False)
        for device in devices:
            if str(device.get("mode") or "").lower() != "push":
                continue
            transport = str(device.get("transport") or "").lower()
            port = int(device.get("listen_port") or 0)
            if port <= 0 or port > 65535:
                continue
            if transport == "tcp":
                await self._start_tcp_listener(device, port)
            elif transport == "udp":
                await self._start_udp_listener(device, port)

    async def _close_listeners(self) -> None:
        for server in list(self._tcp_servers.values()):
            server.close()
            try:
                await server.wait_closed()
            except Exception:
                pass
        self._tcp_servers.clear()
        for transport in list(self._udp_transports.values()):
            transport.close()
        self._udp_transports.clear()

    async def _start_tcp_listener(self, device: dict[str, Any], port: int) -> None:
        device_id = int(device["id"])

        async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            peer = writer.get_extra_info("peername")
            source_ip = peer[0] if isinstance(peer, tuple) and peer else ""
            try:
                data = await asyncio.wait_for(reader.read(65535), timeout=float(device.get("connection_timeout_seconds") or 5))
                current = await store.get_device(device_id)
                if current:
                    await ingest_raw(current, data, source_ip=source_ip)
            except DeviceIntegrationError as exc:
                await store.add_log(device_id, "warning", exc.message)
            except Exception as exc:
                await store.add_log(device_id, "error", f"TCP handler error: {exc}")
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

        try:
            server = await asyncio.start_server(_handle, host="0.0.0.0", port=port)
            self._tcp_servers[device_id] = server
            await store.add_log(device_id, "info", f"TCP listener started on port {port}")
        except OSError as exc:
            await store.add_log(device_id, "error", f"TCP listen failed on {port}: {exc}")
            await store.touch_connection(device_id, status="error", error=str(exc))

    async def _start_udp_listener(self, device: dict[str, Any], port: int) -> None:
        device_id = int(device["id"])

        class _Protocol(asyncio.DatagramProtocol):
            def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
                create_background_task(
                    self._ingest(data, addr[0] if addr else ""),
                    name=f"udp_ingest_{device_id}",
                )

            async def _ingest(self, data: bytes, source_ip: str) -> None:
                try:
                    current = await store.get_device(device_id)
                    if current:
                        await ingest_raw(current, data, source_ip=source_ip)
                except Exception as exc:
                    await store.add_log(device_id, "error", f"UDP ingest error: {exc}")

        try:
            loop = asyncio.get_running_loop()
            transport, _protocol = await loop.create_datagram_endpoint(
                _Protocol,
                local_addr=("0.0.0.0", port),
            )
            self._udp_transports[device_id] = transport  # type: ignore[assignment]
            await store.add_log(device_id, "info", f"UDP listener started on port {port}")
        except OSError as exc:
            await store.add_log(device_id, "error", f"UDP listen failed on {port}: {exc}")
            await store.touch_connection(device_id, status="error", error=str(exc))

    async def _poll_loop(self) -> None:
        while not self._stopping:
            try:
                devices = await store.list_devices(include_disabled=False)
                for device in devices:
                    if str(device.get("mode") or "").lower() != "polling":
                        continue
                    adapter = adapter_registry.get(str(device.get("adapter_key") or ""))
                    if adapter is None:
                        continue
                    try:
                        events = await adapter.poll(device)
                        if events:
                            # Re-ingest through store using already-normalized events
                            for event in events:
                                data = event.to_dict() if hasattr(event, "to_dict") else dict(event)
                                await store.insert_event(int(device["id"]), data)
                            await store.touch_connection(
                                int(device["id"]),
                                status="online",
                                last_received_data=f"polled {len(events)} event(s)",
                            )
                    except Exception as exc:
                        await store.touch_connection(
                            int(device["id"]),
                            status="error",
                            error=str(exc),
                        )
                        await store.add_log(int(device["id"]), "error", f"Poll failed: {exc}")
                    await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Device integration poll loop error: {}", exc)
            await asyncio.sleep(5)


device_integration_service = DeviceIntegrationService()
