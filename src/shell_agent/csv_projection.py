"""Project named CSV columns without running model-generated code."""

import csv
import io
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from .listeners import pinned_workspace
from .log_archive import local_file, source_identity
from .output_files import WorkspaceFilePath
from .workspace_files import open_readonly


class CsvProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: WorkspaceFilePath
    destination: WorkspaceFilePath
    columns: list[str] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_selection(self):
        if self.source.casefold() == self.destination.casefold() or any(
            "/" in name or Path(name).suffix.lower() != ".csv" for name in (self.source, self.destination)
        ):
            raise PydanticCustomError("invalid_csv_path", "Name two distinct CSV files in the workspace root.")
        if len(set(self.columns)) != len(self.columns) or not all(self.columns):
            raise ValueError("Choose distinct, nonempty column names.")
        return self


def project_csv(workspace, reviewed, selection, signature, limit):
    with pinned_workspace(workspace, reviewed) as folder:
        with os.fdopen(open_readonly(folder / selection.source), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not local_file(opened) or source_identity(opened, fd=stream.fileno()) != signature:
                raise ValueError("The CSV changed after review. Review the new source.")
            initial = source_identity(opened, fd=stream.fileno())
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise ValueError(f"The source CSV exceeds {limit // 1024} KiB.")
            if initial != source_identity(os.fstat(stream.fileno()), fd=stream.fileno()):
                raise ValueError("The CSV changed during reading.")
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, [])
    if any(header.count(name) != 1 for name in selection.columns):
        raise ValueError("Each selected column must appear exactly once in the CSV header.")
    indices = [header.index(name) for name in selection.columns]
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(selection.columns)
    count = 0
    for row in reader:
        if len(row) != len(header):
            raise ValueError(f"CSV record {count + 2} has a different field count from its header.")
        writer.writerow([row[index] for index in indices])
        count += 1
    return output.getvalue().encode("utf-8"), count
