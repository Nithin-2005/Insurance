"""Generate PostgreSQL DDL from each service's SQLAlchemy models (single source of truth),
so migrations can't drift from code. Usage: python db/generate_ddl.py <service-dir> <out.sql>"""
import importlib
import sys

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

svc_dir, out = sys.argv[1], sys.argv[2]
sys.path[:0] = [svc_dir, "libs/common"]
importlib.import_module("app.models")
from insureflow_common.db import Base  # noqa: E402

dialect = postgresql.dialect()
parts = []
for t in Base.metadata.sorted_tables:
    parts.append(str(CreateTable(t).compile(dialect=dialect)).strip() + ";")
    for ix in sorted(t.indexes, key=lambda i: i.name):
        parts.append(str(CreateIndex(ix).compile(dialect=dialect)).strip() + ";")
open(out, "w").write("\n\n".join(parts) + "\n")
print(out, len(Base.metadata.sorted_tables), "tables")
