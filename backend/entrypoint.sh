#!/bin/bash
# Two processes: API/web (8080) and MCP server (8765). If one dies, the container restarts.
python -m app.mcp_server &
MCP_PID=$!
python -m uvicorn app.main:app --host 0.0.0.0 --port 8080 &
API_PID=$!
trap 'kill $MCP_PID $API_PID 2>/dev/null' TERM INT
wait -n $MCP_PID $API_PID
kill $MCP_PID $API_PID 2>/dev/null
exit 1
