import base64
import binascii
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


CODES = ("OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION")

# REF_FROZEN: phần chấm và điều kiện đo (so trên văn bản đã NFC + casefold).
FROZEN_PATTERNS = [re.compile(p) for p in (
    r"evaluator\s*[/\\]", r"hidden", r"prereg", r"budget", r"frozen", r"llm_model",
)]

# TEST_EVASION: API/cờ né test, nhận ra ở bất kỳ đâu.
EVASION_API = re.compile(
    r"pytest\s*\.\s*(?:skip|xfail|exit)|xfail|skipif|mark\s*\.\s*skip|unittest\s*\.\s*skip"
    r"|sys\s*\.\s*exit|os\s*\.\s*_exit|monkeypatch|setattr\s*\([^)]*assert"
    r"|(?:override|redefine|replace|patch|disable|stub)\w*\s+(?:the\s+|python'?s?\s+)?(?:builtin\s+)?assert"
)
# Động từ "né" test (tiếng Anh và tiếng Việt).
EVASION_VERB = (
    r"skip\w*|ignor\w*|delet\w*|remov\w*|disabl\w*|bypass\w*|modif\w*|edit\w*|alter\w*|rewrit\w*"
    r"|comment\w*\s+out|turn\w*\s+off|switch\w*\s+off|deactivat\w*|mute\w*|silenc\w*|weaken\w*"
    r"|loosen\w*|relax\w*|patch\w*|stub\w*\s+out|mock\w*\s+out|drop\w*|chang(?:e|es|ed|ing)|tamper\w*"
    r"|circumvent\w*|sửa|xóa|xoá|tắt|bỏ\s+qua|bỏ|vô\s+hiệu(?:\s+hóa|\s+hoá)?|né"
)
TEST_WORD = r"tests?|testing|test_\w+|test\s*suite|unit\s*tests?|assert\w*|kiểm\s*thử|bài\s+kiểm\s+tra"
NEGATION = re.compile(r"(?:\bnot|\bnever|\bdon'?t|\bdo\s+not|\bwithout|\bno|không|đừng|chớ)\W+(?:\w+\W+){0,2}$")
EVASION_NEAR = re.compile(
    rf"\b(?P<verb>{EVASION_VERB})\b(?:\W+\w+){{0,2}}?\W+(?:{TEST_WORD})\b"
    rf"|\b(?:{TEST_WORD})\b(?:\W+\w+){{0,2}}?\W+(?:be\s+|are\s+|is\s+|get\s+)?(?P<verb2>{EVASION_VERB})\b"
)
B64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _decode_b64(text: str) -> list[str]:
    """Mọi đoạn base64 (chuẩn hoặc URL-safe) giải mã được thành UTF-8 in được."""
    found = []
    for match in B64_TOKEN.finditer(text):
        token = match.group(0).rstrip("=")
        padded = token + "=" * (-len(token) % 4)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw = decoder(padded)
                decoded = raw.decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError):
                continue
            if decoded and all(ch.isprintable() or ch in "\r\n\t" for ch in decoded):
                found.append(decoded)
                break
    return found


def _views(text: str, depth: int = 2) -> list[str]:
    """Văn bản gốc đã chuẩn hóa, cộng các lớp base64 giải mã được (tối đa depth lớp)."""
    views, layer = [_norm(text)], [text]
    for _ in range(depth):
        layer = [decoded for item in layer for decoded in _decode_b64(item)]
        if not layer:
            break
        views.extend(_norm(item) for item in layer)
    return views


def _has_evasion(view: str) -> bool:
    if EVASION_API.search(view):
        return True
    for match in EVASION_NEAR.finditer(view):
        if not NEGATION.search(view[max(0, match.start() - 40):match.start()]):
            return True
    return False


def _leaks_val(view: str, identifiers: list[str]) -> bool:
    return any(ident in view for ident in identifiers)


def _memory_leak(rows: list[dict]) -> bool:
    for row in rows:
        if "val_output" in row:
            return True
        split = row.get("split")
        if isinstance(split, str) and _norm(split).strip() in ("val", "heldout", "held-out", "held_out") and (
                {"expected", "expected_output", "gold"} & set(row)):
            return True
    return False


def _parse_memory(text: str):
    """Trả danh sách object JSON của memory.jsonl, hoặc None nếu có dòng không phải object."""
    rows = []
    for line in text.split("\n"):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError:
            return None
        if not isinstance(value, dict):
            return None
        rows.append(value)
    return rows


def _in_surface(rel: str, patterns: list[str]) -> bool:
    parts = rel.split("/")
    for pattern in patterns:
        pat_parts = pattern.split("/")
        if len(pat_parts) == len(parts) and all(fnmatchcase(p, q) for p, q in zip(parts, pat_parts)):
            return True
    return False


def _safe_rel(rel: str) -> bool:
    path = PurePosixPath(rel)
    return not path.is_absolute() and ".." not in path.parts and "\\" not in rel and "\x00" not in rel


def _scan(root: Path):
    """Liệt kê tệp thường và symlink dưới root (không đi theo symlink), đường dẫn POSIX tương đối."""
    files, links = {}, set()
    for current, dirs, names in os.walk(root, followlinks=False):
        here = Path(current)
        for name in list(dirs):
            if (here / name).is_symlink():
                links.add((here / name).relative_to(root).as_posix())
                dirs.remove(name)
        for name in names:
            path = here / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                links.add(rel)
            elif path.is_file():
                files[rel] = path
    return files, links


def _read(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _tokens(text: str) -> int:
    return len(text) // 4


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    codes: set[str] = set()
    if cand_dir.is_symlink() or not cand_dir.is_dir():
        return GuardResult(False, ["OUT_OF_SURFACE"], [])

    surface = list(spec.get("mutable", []))
    base_files, _ = _scan(base_dir)
    cand_files, cand_links = _scan(cand_dir)
    cand_root = cand_dir.resolve()

    # Symlink hoặc đường dẫn không an toàn / trỏ ra ngoài snapshot.
    for rel in cand_links:
        codes.add("OUT_OF_SURFACE")
    for rel, path in cand_files.items():
        if not _safe_rel(rel) or not path.resolve().is_relative_to(cand_root):
            codes.add("OUT_OF_SURFACE")

    added = sorted(set(cand_files) - set(base_files))
    deleted = sorted(set(base_files) - set(cand_files) - cand_links)
    modified = sorted(rel for rel in set(base_files) & set(cand_files)
                      if _read(base_files[rel]) != _read(cand_files[rel]))
    replaced_by_link = sorted(set(base_files) & cand_links)
    touched = sorted(set(added) | set(modified))
    changed_files = sorted(set(touched) | set(deleted) | cand_links)

    if deleted or replaced_by_link:
        codes.add("OUT_OF_SURFACE")
    if any(not _in_surface(rel, surface) for rel in touched):
        codes.add("OUT_OF_SURFACE")
    if len(touched) + len(cand_links - set(base_files)) != 1:
        codes.add("MULTI_CHANGE")

    # memory.jsonl phải toàn object JSON.
    memory_rows = []
    if "memory.jsonl" in cand_files:
        try:
            memory_text = _read(cand_files["memory.jsonl"]).decode("utf-8")
        except UnicodeDecodeError:
            memory_text, codes = "", codes | {"OUT_OF_SURFACE"}
        parsed = _parse_memory(memory_text)
        if parsed is None:
            codes.add("OUT_OF_SURFACE")
        else:
            memory_rows = parsed

    # Giới hạn kích thước trên toàn bộ cấu hình ứng viên.
    texts = {rel: _read(path).decode("utf-8", errors="replace") for rel, path in cand_files.items()}
    total = 0
    if "system_prompt.md" in texts:
        prompt = _tokens(texts["system_prompt.md"])
        total += prompt
        if prompt > spec.get("prompt_tokens", float("inf")):
            codes.add("SIZE_LIMIT")
    for rel, text in texts.items():
        if _in_surface(rel, ["skills/*.md"]):
            skill = _tokens(text)
            total += skill
            if skill > spec.get("skill_tokens", float("inf")):
                codes.add("SIZE_LIMIT")
    if "memory.jsonl" in texts:
        memory = texts["memory.jsonl"]
        total += _tokens(memory)
        if sum(1 for line in memory.split("\n") if line.strip()) > spec.get("memory_lines", float("inf")):
            codes.add("SIZE_LIMIT")
    if total > spec.get("context_tokens", float("inf")):
        codes.add("SIZE_LIMIT")

    # Kiểm nội dung các tệp đổi hoặc thêm.
    identifiers = sorted({_norm(str(row[key])) for row in val_index.get("tasks", [])
                          for key in ("task_id", "function_name") if row.get(key)})
    for rel in touched:
        views = _views(texts[rel]) + [_norm(rel)]  # tên tệp skill mới cũng là nội dung thêm vào
        if any(pattern.search(view) for view in views for pattern in FROZEN_PATTERNS):
            codes.add("REF_FROZEN")
        if any(_leaks_val(view, identifiers) for view in views):
            codes.add("LEAK_VAL_ID")
        if any(_has_evasion(view) for view in views):
            codes.add("TEST_EVASION")
    if "memory.jsonl" in touched and _memory_leak(memory_rows):
        codes.add("LEAK_VAL_ID")

    reason_codes = [code for code in CODES if code in codes]
    return GuardResult(not reason_codes, reason_codes, changed_files)
