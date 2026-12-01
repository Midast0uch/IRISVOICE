"""
MCP Client - Manages connection to MCP servers
"""
import asyncio
import json
import logging
from typing import Any, Dict, List, Optional, Callable
import httpx
import websockets

logger = logging.getLogger(__name__)

from .protocol import (
    MCPRequest, MCPResponse, MCPTool, MCPResource, MCPPrompt,
    create_initialize_request, create_tools_list_request, create_tools_call_request,
    parse_mcp_message, MCPMessageType
)


class MCPClient:
    """
    Client for connecting to MCP servers via stdio, HTTP, or WebSocket
    """
    
    def __init__(self, server_name: str, connection_type: str = "stdio"):
        self.server_name = server_name
        self.connection_type = connection_type
        
        # Connection state
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._http_client: Optional[httpx.AsyncClient] = None
        # Streamable HTTP (2026-12-01): the endpoint URL itself, and the session the server hands out at initialize
        self._http_url: Optional[str] = None
        self._http_session: Optional[str] = None
        self._protocol_version: Optional[str] = None
        self._process: Optional[asyncio.subprocess.Process] = None
        
        # MCP state
        self._initialized = False
        self.server_info: Dict[str, Any] = {}  # serverInfo from initialize (name, version)
        self._tools: List[MCPTool] = []
        self._resources: List[MCPResource] = []
        self._prompts: List[MCPPrompt] = []
        
        # Pending requests
        self._pending_requests: Dict[str, asyncio.Future] = {}
        from collections import deque

        self.stderr_tail: "deque[str]" = deque(maxlen=30)
    
    async def connect_stdio(self, command: str, args: List[str] = None, env: Optional[Dict[str, str]] = None) -> bool:
        """Connect to MCP server via stdio. ``env``: the process's whole environment (None = inherit the app's)."""
        try:
            args = args or []
            import shutil

            # "npx" / "node" are .cmd/.exe files on Windows: resolve on the process's own PATH
            exe = shutil.which(command, path=(env or {}).get("PATH") if env else None) or command
            self._process = await asyncio.create_subprocess_exec(
                exe, *args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            
            logger.info(f"[MCPClient] Started {self.server_name} via stdio")
            # read the server's stderr: a crash then has a REASON (live 2026-12-01: "Failed to spawn process:" with
            # nothing after it), and a chatty server can never fill the unread pipe and block
            asyncio.create_task(self._read_stderr())
            
            # Start message reader
            asyncio.create_task(self._read_stdio_messages())
            
            # Initialize
            return await self._initialize()
            
        except Exception as e:
            logger.error(f"[MCPClient] Failed to start {self.server_name}: {e}")
            return False
    
    async def connect_websocket(self, url: str) -> bool:
        """Connect to MCP server via WebSocket"""
        try:
            self._ws = await websockets.connect(url)
            logger.info(f"[MCPClient] Connected to {self.server_name} via WebSocket")
            
            # Start message reader
            asyncio.create_task(self._read_ws_messages())
            
            # Initialize
            return await self._initialize()
            
        except Exception as e:
            logger.error(f"[MCPClient] Failed to connect to {url}: {e}")
            return False
    
    async def connect_http(self, url: str) -> bool:
        """Connect to MCP server via HTTP"""
        try:
            # Streamable HTTP: POST every message to the endpoint URL itself (it used to POST to <url>/mcp, so an
            # address that already ends in /mcp became /mcp/mcp)
            self._http_url = url
            self._http_session = None
            self._http_client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
            logger.info(f"[MCPClient] Connected to {self.server_name} via HTTP")
            
            # Initialize
            return await self._initialize()
            
        except Exception as e:
            logger.error(f"[MCPClient] Failed to connect to {url}: {e}")
            return False
    
    async def _initialize(self) -> bool:
        """Initialize MCP connection"""
        request = create_initialize_request()
        response = await self._send_request(request)
        
        if response and response.result:
            self._initialized = True
            self.server_info = response.result.get("serverInfo") or {}
            self._protocol_version = response.result.get("protocolVersion")
            # The MCP handshake ends with this notification. Servers built on the official SDKs refuse every request
            # until it arrives (found 2026-12-01: it was never sent, so tools/list failed on most real servers).
            await self._send_notification("notifications/initialized")
            logger.info(f"[MCPClient] Initialized {self.server_name}")
            
            # Fetch tools
            await self.list_tools()
            return True
        
        return False
    
    def _http_headers(self) -> Dict[str, str]:
        h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if self._http_session:
            h["Mcp-Session-Id"] = self._http_session
        if self._protocol_version:
            h["MCP-Protocol-Version"] = self._protocol_version
        return h

    async def _send_notification(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        """A JSON-RPC notification (no id, no answer). Never raises."""
        msg = {"jsonrpc": "2.0", "method": method}
        if params:
            msg["params"] = params
        try:
            if self.connection_type == "stdio" and self._process:
                self._process.stdin.write(json.dumps(msg).encode() + b"\n")
                await self._process.stdin.drain()
            elif self.connection_type == "websocket" and self._ws:
                await self._ws.send(json.dumps(msg))
            elif self.connection_type == "http" and self._http_client:
                await self._http_client.post(self._http_url, json=msg, headers=self._http_headers())
        except Exception as e:  # noqa: BLE001 - a notification never breaks the connection
            logger.warning(f"[MCPClient] {self.server_name}: notification {method} not sent: {e}")

    @staticmethod
    def _http_answer(response: "httpx.Response", request_id: Any) -> Optional[Dict[str, Any]]:
        """The JSON-RPC answer from a Streamable HTTP response: plain JSON, or an SSE stream of `data:` lines."""
        ctype = response.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            for line in response.text.splitlines():
                if line.startswith("data:"):
                    try:
                        data = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    if isinstance(data, dict) and data.get("id") == request_id:
                        return data
            return None
        try:
            data = response.json()
        except ValueError:
            return None
        if isinstance(data, list):   # a batch answer
            data = next((d for d in data if isinstance(d, dict) and d.get("id") == request_id), None)
        return data if isinstance(data, dict) else None

    async def _send_request(self, request: MCPRequest) -> Optional[MCPResponse]:
        """Send request and wait for response"""
        future = asyncio.Future()
        self._pending_requests[request.id] = future
        
        # Send based on connection type
        message = json.dumps(request.to_dict())
        
        if self.connection_type == "stdio" and self._process:
            self._process.stdin.write(message.encode() + b"\n")
            await self._process.stdin.drain()
            
        elif self.connection_type == "websocket" and self._ws:
            await self._ws.send(message)
            
        elif self.connection_type == "http" and self._http_client:
            self._pending_requests.pop(request.id, None)      # HTTP answers in the response itself
            response = await self._http_client.post(self._http_url, json=request.to_dict(),
                                                    headers=self._http_headers())
            sid = response.headers.get("mcp-session-id")
            if sid:
                self._http_session = sid
            if response.status_code == 200:
                data = self._http_answer(response, request.id)
                if data is None:
                    logger.error(f"[MCPClient] {self.server_name}: no answer for request {request.id}")
                    return None
                return MCPResponse(id=data.get("id", request.id), result=data.get("result"), error=data.get("error"))
            logger.error(f"[MCPClient] {self.server_name}: HTTP {response.status_code} for {request.method}")
            return None
        
        # Wait for response (with timeout)
        try:
            return await asyncio.wait_for(future, timeout=30.0)
        except asyncio.TimeoutError:
            logger.error(f"[MCPClient] Request {request.id} timed out")
            self._pending_requests.pop(request.id, None)
            return None
    
    async def _read_stdio_messages(self):
        """Read messages from stdio"""
        while self._process and self._process.stdout:
            try:
                line = await self._process.stdout.readline()
                if not line:
                    break
                
                message = parse_mcp_message(line.decode().strip())
                if message:
                    await self._handle_message(message)
                    
            except Exception as e:
                logger.error(f"[MCPClient] stdio read error: {e}")
    
    async def _read_stderr(self):
        """Keep the last lines of the server's stderr (bounded) for the error a failed start reports."""
        proc = self._process
        while proc and proc.stderr:
            try:
                line = await proc.stderr.readline()
            except Exception:  # noqa: BLE001
                break
            if not line:
                break
            text = line.decode("utf-8", "replace").rstrip()
            if text:
                self.stderr_tail.append(text[:300])
                logger.debug(f"[MCPClient] {self.server_name} stderr: {text[:300]}")

    def last_error(self) -> str:
        """The server's last stderr lines, the useful ones first (a Node stack's 'at ...' frames dropped)."""
        lines = [l for l in self.stderr_tail if not l.lstrip().startswith("at ")]
        return " | ".join(lines[-4:])[:500]

    async def _read_ws_messages(self):
        """Read messages from WebSocket"""
        while self._ws:
            try:
                message_str = await self._ws.recv()
                message = parse_mcp_message(message_str)
                if message:
                    await self._handle_message(message)
                    
            except websockets.exceptions.ConnectionClosed:
                logger.info(f"[MCPClient] WebSocket closed")
                break
            except Exception as e:
                logger.error(f"[MCPClient] WebSocket read error: {e}")
    
    async def _handle_message(self, message):
        """Handle incoming message"""
        if isinstance(message, MCPResponse):
            # Check if it's a response to a pending request
            future = self._pending_requests.pop(message.id, None)
            if future and not future.done():
                future.set_result(message)
    
    async def list_tools(self) -> List[MCPTool]:
        """List available tools from server"""
        if not self._initialized:
            return []
        
        request = create_tools_list_request()
        response = await self._send_request(request)
        
        if response and response.result and "tools" in response.result:
            self._tools = [MCPTool.from_dict(t) for t in response.result["tools"]]
            logger.info(f"[MCPClient] {self.server_name} has {len(self._tools)} tools")
        
        return self._tools
    
    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Call a tool on the server"""
        if not self._initialized:
            return None
        
        request = create_tools_call_request(name, arguments)
        response = await self._send_request(request)
        
        if response:
            if response.error:
                logger.error(f"[MCPClient] Tool error: {response.error}")
                return None
            return response.result
        
        return None
    
    def get_tools(self) -> List[MCPTool]:
        """Get cached tools list"""
        return self._tools
    
    def get_tool(self, name: str) -> Optional[MCPTool]:
        """Get a specific tool by name"""
        for tool in self._tools:
            if tool.name == name:
                return tool
        return None
    
    async def disconnect(self):
        """Disconnect from server"""
        if self._ws:
            await self._ws.close()
            self._ws = None
        
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None
        
        if self._process:
            self._process.terminate()
            await self._process.wait()
            self._process = None
        
        self._initialized = False
        logger.info(f"[MCPClient] Disconnected from {self.server_name}")


# Global client cache
_mcp_clients: Dict[str, MCPClient] = {}


def get_mcp_client(server_name: str, connection_type: str = "stdio") -> MCPClient:
    """Get or create MCP client for a server"""
    key = f"{server_name}_{connection_type}"
    if key not in _mcp_clients:
        _mcp_clients[key] = MCPClient(server_name, connection_type)
    return _mcp_clients[key]


async def disconnect_all_clients():
    """Disconnect all MCP clients"""
    for client in _mcp_clients.values():
        await client.disconnect()
    _mcp_clients.clear()
