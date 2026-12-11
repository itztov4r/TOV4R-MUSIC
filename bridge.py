"""Private MCP stdio service. Run beside bot.py using the same DATA_DIR."""
from dotenv import load_dotenv
load_dotenv()
from mcp.server.fastmcp import FastMCP
import state

server = FastMCP("tov4r")

@server.tool()
def recent_activity() -> str:
    """Get recent observed server events."""
    return state.recent()

@server.tool()
def suggest_change() -> str:
    """Generate an activity-based proposal. Show its exact scope and ID to the owner."""
    return state.propose()

@server.tool()
def approve_change(proposal_id: int) -> str:
    """Queue this proposal only when the owner explicitly approves this specific proposal."""
    return state.approve(proposal_id)

@server.tool()
def change_status(proposal_id: int) -> str:
    """Check execution outcome for an approved proposal."""
    return state.status(proposal_id)

if __name__ == "__main__":
    server.run(transport="stdio")
