"""Subprocess bridge invoking `Game.Engine --dump-default-hook` and `--physics-sim`."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_ENGINE_DLL = REPO_ROOT / "Game.Engine" / "bin" / "Debug" / "net7.0" / "Game.Engine.dll"


class CSharpPhysicsBridge:
    """Runs deterministic headless physics simulations directly inside the real C# `Game.Engine`."""

    def __init__(self, engine_dll: Path | None = None) -> None:
        self.engine_dll = Path(engine_dll) if engine_dll is not None else DEFAULT_ENGINE_DLL

    def _base_command(self) -> list[str]:
        if self.engine_dll.is_file():
            return ["dotnet", str(self.engine_dll)]
        return ["dotnet", "run", "--project", str(REPO_ROOT / "Game.Engine"), "--no-build", "--"]

    def dump_default_hook(self) -> dict[str, Any]:
        """Reads canonical `Hook.Default` directly from the compiled C# binary."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "default_hook.json"
            cmd = [*self._base_command(), "--dump-default-hook", str(out_path)]
            proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                raise RuntimeError(
                    f"C# --dump-default-hook failed (exit {proc.returncode}): {proc.stderr or proc.stdout}"
                )
            return json.loads(out_path.read_text(encoding="utf-8-sig"))

    def run_batch(self, scenarios: list[dict[str, Any]]) -> dict[str, Any]:
        """Executes a batch of simulation scenarios in a single headless C# invocation."""
        with tempfile.TemporaryDirectory() as tmpdir:
            req_path = Path(tmpdir) / "request.json"
            out_path = Path(tmpdir) / "output.json"
            req_path.write_text(json.dumps({"Scenarios": scenarios}), encoding="utf-8")
            cmd = [*self._base_command(), "--physics-sim", str(req_path), str(out_path)]
            proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                raise RuntimeError(
                    f"C# --physics-sim failed (exit {proc.returncode}): {proc.stderr or proc.stdout}"
                )
            return json.loads(out_path.read_text(encoding="utf-8-sig"))
