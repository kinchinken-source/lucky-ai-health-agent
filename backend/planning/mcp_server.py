"""Local stdio-only adapter. Explicit isolated DB, SQL read-only enforcement, no mutations."""
import argparse
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent
from backend.config import ROOT
from backend.database.store import Store
from backend.agent.tools import BusinessTools


class ReadOnlyStore(Store):
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=1)
        db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON')
        try:yield db
        finally:db.close()


def server(path):
    path=Path(path).resolve()
    if not path.is_file() or path==ROOT/'data/lucky.db' or ROOT/'data' in path.parents:
        raise ValueError('MCP demo requires an existing isolated SQLite database outside data/')
    tools=BusinessTools(ReadOnlyStore(path,'Asia/Shanghai'))
    async def boundary(ctx, call_next):
        if ctx.method == 'tools/call':
            params=ctx.params or {}
            if params.get('name') not in {'get_today_health','get_health_trend'} or params.get('arguments',{}) != {}:
                return CallToolResult(content=[TextContent(text='INVALID_TOOL_ARGUMENTS: only allowlisted parameterless reads are permitted')],isError=True)
        return await call_next(ctx)
    app=MCPServer('Lucky read-only local tools',version='2.0',log_level='ERROR',middleware=[boundary])

    @app.tool()
    def get_today_health() -> dict:
        """Read the isolated database's current day; never writes or settles rewards."""
        try:return {**tools.execute('get_today_health'),'dataset_origin':'synthetic'}
        except sqlite3.Error:return {'error':{'code':'DATABASE_UNAVAILABLE','message':'数据读取失败。'}}

    @app.tool()
    def get_health_trend() -> dict:
        """Read seven local days from the explicit isolated database."""
        try:return {**tools.execute('get_health_trend'),'dataset_origin':'synthetic'}
        except sqlite3.Error:return {'error':{'code':'DATABASE_UNAVAILABLE','message':'数据读取失败。'}}

    return app


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--db',required=True)
    server(parser.parse_args().db).run(transport='stdio')


if __name__=='__main__':main()
