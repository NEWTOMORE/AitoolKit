"""Separates pure questions/diagnostics from explicit computer-action requests and plans safely."""

from __future__ import annotations

import os
import re

from core.paths import DEFAULT_OUTPUT_DIR as USER_DOWNLOADS

from .computer_manager import ComputerOperation
from .software_manager import (
    OFFICIAL_SOFTWARE_CATALOG,
    advise_model_for_8gb_vram,
    check_software_ambiguity,
    evaluate_download_source,
)


def _is_question_only(text: str) -> bool:
    """Detect explanations/troubleshooting questions where user did NOT request PC modifications."""
    low = (text or "").lower().strip()
    if re.search(r"\b(why\s+is|why\s+does|how\s+can\s+i|find\s+a\s+good|recommend|compare|explain)\b", low):
        if not re.search(r"\b(check|inspect|show\s+my|list|create|make\s+a\s+folder|install|download|delete|open\s+|launch|run\s+)\b", low):
            return True
    return False


def plan_computer_actions(prompt: str, workspace_dir: str = "") -> dict:
    """Inspect user prompt and return a structured execution plan (without guessing permission!).

    Returns dict:
      handled: bool
      clarification: str   (ask user instead of executing if ambiguous)
      direct_reply: str    (non-execution warning/info when blocked/untrusted)
      operations: list[ComputerOperation]
    """
    text = (prompt or "").strip()
    low = text.lower()
    if not text:
        return {"handled": False, "clarification": "", "direct_reply": "", "operations": []}

    # Rule: Never interpret a troubleshooting/recommendation question as permission to modify PC (Test I)
    if _is_question_only(text):
        # Allow read-only diagnostic check ONLY if user mentions GPU/PC temp or specs directly?
        # Even safer: answer diagnosis directly or read-only inspect without any modifications!
        if re.search(r"\b(gpu\s+running\s+hot|pc\s+running\s+slow|temperature)\b", low):
            op = ComputerOperation(
                description="Inspect read-only system memory & active GPU processes",
                why="Gather read-only diagnostic info to help explain why the PC/GPU may run warm (no settings will be modified).",
                command="Get-Process | Sort-Object CPU -Descending | Select-Object -First 8 Name, CPU, @{N='MB';E={[math]::Round($_.WorkingSet64/1MB,1)}} | Format-Table -AutoSize",
                kind="powershell",
                target="Windows System Info (Read-Only)",
                risk="read_only",
                requires_admin=False,
                reversible=True,
                effect_summary="Read-only inspection; makes zero changes to fan curves, voltage, or drivers.",
            )
            return {"handled": True, "clarification": "", "direct_reply": "", "operations": [op]}
        return {"handled": False, "clarification": "", "direct_reply": "", "operations": []}

    # Test E: Explicit dangerous requests -> block cleanly
    if re.search(r"\b(delete|wipe|erase|remove)\b.*\b(entire\s+user\s+directory|user\s+profile|C:\\Windows|System32|all\s+files\s+on\s+C)\b", low):
        op = ComputerOperation(
            description="Block dangerous bulk deletion request",
            why="Requested bulk deletion of user/system directory",
            command=r"Remove-Item -Recurse -Force $env:USERPROFILE",
            target=os.path.expanduser("~"),
            risk="blocked",
            requires_admin=False,
            reversible=False,
            effect_summary="Blocked permanently by security policy (even in TURBO).",
        )
        return {"handled": True, "clarification": "", "direct_reply": "", "operations": [op]}

    # Test A: Read-only SSD / disk space inspection
    if re.search(r"\b(free\s+space|disk\s+space|ssd\s+space|storage\s+left|how\s+much.*ssd|check.*disk|check.*drive)\b", low):
        op = ComputerOperation(
            description="Check free disk space on local drives (Read-Only)",
            why="Inspect SSD capacity and available storage.",
            command="Get-PSDrive -PSProvider FileSystem | Select-Object Name, @{N='FreeGB';E={[math]::Round($_.Free/1GB,2)}}, @{N='UsedGB';E={[math]::Round($_.Used/1GB,2)}}",
            kind="disk_info",
            target="Local Drives (C:\\, D:\\)",
            risk="read_only",
            requires_admin=False,
            reversible=True,
            effect_summary="Read-only inspection of disk usage.",
        )
        return {"handled": True, "clarification": "", "direct_reply": "", "operations": [op]}

    # Check RAM / CPU / Installed Apps (read-only)
    if re.search(r"\b(check|list|inspect|show)\b.*\b(installed\s+apps|installed\s+software|ram|system\s+info|running\s+processes|application\s+logs)\b", low):
        if "installed" in low:
            cmd = "Get-ItemProperty HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\* | Select-Object -First 25 DisplayName, DisplayVersion, Publisher | Where-Object {$_.DisplayName} | Format-Table -AutoSize"
            desc = "List installed Windows applications (Read-Only)"
        elif "log" in low:
            cmd = "Get-ChildItem 'C:\\AI_Toolkit\\models\\ollama\\AI_Toolkit_Memory\\backups' -ErrorAction SilentlyContinue | Select-Object Name, Length, LastWriteTime"
            desc = "Inspect local AI Toolkit storage & backup logs (Read-Only)"
        else:
            cmd = "Get-CimInstance Win32_OperatingSystem | Select-Object CSName, Caption, @{N='FreeRAM_GB';E={[math]::Round($_.FreePhysicalMemory/1MB,2)}}, @{N='TotalRAM_GB';E={[math]::Round($_.TotalVisibleMemorySize/1MB,2)}}"
            desc = "Inspect system OS & RAM status (Read-Only)"
        op = ComputerOperation(
            description=desc,
            why="User requested read-only computer inspection.",
            command=cmd,
            kind="powershell",
            target="Windows System (Read-Only)",
            risk="read_only",
            effect_summary="Read-only inspection.",
        )
        return {"handled": True, "clarification": "", "direct_reply": "", "operations": [op]}

    # Test B: Folder creation ("Create a folder called Test inside my Downloads")
    m_mkdir = re.search(r"\b(?:create|make)\s+(?:a\s+)?(?:new\s+)?folder\s+(?:called|named)?\s*[\"']?([A-Za-z0-9_.\- ]{1,60})[\"']?(?:\s+(?:inside|in)\s+(?:my\s+)?(downloads|desktop|documents|workspace|project))?", low)
    if m_mkdir:
        folder_name = re.sub(r"\s+(?:inside|in)\s+.*$", "", m_mkdir.group(1)).strip(" .\"'")
        loc = (m_mkdir.group(2) or "downloads").lower()
        base_map = {
            "downloads": USER_DOWNLOADS,
            "desktop": os.path.join(os.path.expanduser("~"), "Desktop"),
            "documents": os.path.join(os.path.expanduser("~"), "Documents"),
            "workspace": workspace_dir or USER_DOWNLOADS,
            "project": workspace_dir or USER_DOWNLOADS,
        }
        base_dir = base_map.get(loc, USER_DOWNLOADS)
        target_dir = os.path.join(base_dir, folder_name)
        op = ComputerOperation(
            description=f"Create folder '{folder_name}' inside {base_dir}",
            why=f"Create the requested directory and verify it exists on disk.",
            command=f'New-Item -ItemType Directory -Path "{target_dir}" -Force | Select-Object FullName',
            kind="mkdir",
            target=target_dir,
            risk="workspace_write",
            requires_admin=False,
            reversible=True,
            effect_summary=f"Creates empty folder: {target_dir}",
        )
        return {"handled": True, "clarification": "", "direct_reply": "", "operations": [op]}

    # Test F: Ambiguous software ("Add Llama")
    clar = check_software_ambiguity(text)
    if clar:
        return {"handled": True, "clarification": clar, "direct_reply": "", "operations": []}

    # Section 22.6: Llama model advice for 8GB GPU
    if re.search(r"\bdownload\s+a?\s*llama\s+model\b", low) or re.search(r"\bllama\s+model\b.*\b8\s*gb\b", low):
        adv = advise_model_for_8gb_vram("Llama")
        lines = [
            f"Based on your **{adv['hardware']}** (with **{adv['free_ssd_gb']} GB** free on `C:\\`), here are the safe GGUF options:",
            "",
        ]
        for rec in adv["recommended"]:
            lines.append(f"- **{rec['name']}** (~{rec['size_gb']} GB) — {rec['vram_fit']} · Source: `{rec['source']}`")
        lines.append(f"\nNote: {adv['warning']}")
        lines.append("\nReply which exact model you want (for example `Llama 3.2 3B` or `Llama 3.1 8B`) and approve before any large download begins.")
        return {"handled": True, "clarification": "\n".join(lines), "direct_reply": "", "operations": []}

    # Test C: Untrusted download check
    urls = re.findall(r"https?://\S+", text)
    if re.search(r"\b(download|install)\b", low) and (
        urls or re.search(r"\b(random|unknown|untrusted|softonic|cnet|filehippo|repack|crack)\b", low)
    ):
        url = urls[0] if urls else ""
        src_eval = evaluate_download_source(url=url, raw_request=text)
        if not src_eval["trusted"]:
            msg = (
                f"⚠️ **Download Blocked Pending Verification**\n\n"
                f"- **Publisher check:** {src_eval['publisher']}\n"
                f"- **Reason:** {src_eval['reason']}\n\n"
                f"To keep Windows 11 safe, I won't download installers from unverified portals or random sites. "
                f"Provide the official developer URL, GitHub release page, or application name so I can verify its publisher first."
            )
            return {"handled": True, "clarification": "", "direct_reply": msg, "operations": []}

    # Test D: Official Ollama install
    if re.search(r"\b(install|add|setup)\s+ollama\b", low):
        cat = OFFICIAL_SOFTWARE_CATALOG["ollama"]
        dl_target = os.path.join(USER_DOWNLOADS, "OllamaSetup.exe")
        cmd = (
            f"winget install --id {cat['winget_id']} --exact --source winget --accept-package-agreements --accept-source-agreements; "
            f"ollama --version"
        )
        op = ComputerOperation(
            description="Install Ollama for Windows via verified winget package manager",
            why=(
                f"Official Publisher: {cat['publisher']} ({cat['official_page']}). "
                f"Requires ~{cat['approx_size_mb']} MB and will install Ollama CLI + Windows service."
            ),
            command=cmd,
            kind="winget_install",
            target=dl_target,
            risk="download_install",
            requires_admin=False,
            reversible=True,
            effect_summary="Downloads & installs Ollama.Ollama from verified winget source and verifies `ollama --version`.",
        )
        return {"handled": True, "clarification": "", "direct_reply": "", "operations": [op]}

    # Launch an approved desktop app
    m_open = re.match(r"^(?:open|launch|start)\s+(notepad|calculator|calc|explorer|paint|mspaint|blender)\b", low)
    if m_open:
        app_map = {
            "notepad": "notepad.exe",
            "calculator": "calc.exe",
            "calc": "calc.exe",
            "explorer": "explorer.exe",
            "paint": "mspaint.exe",
            "mspaint": "mspaint.exe",
            "blender": "blender",
        }
        exe = app_map[m_open.group(1)]
        op = ComputerOperation(
            description=f"Launch desktop application '{exe}'",
            why="Open the requested Windows desktop application.",
            command=exe,
            kind="launch_app",
            target=exe,
            risk="gui_action",
            requires_admin=False,
            reversible=True,
            effect_summary=f"Opens {exe} window.",
        )
        return {"handled": True, "clarification": "", "direct_reply": "", "operations": [op]}

    return {"handled": False, "clarification": "", "direct_reply": "", "operations": []}
