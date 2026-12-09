import json
import re
import shutil
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    config_dir = Path(config_dir)
    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm từ split dev")
        for item in cluster.get("evidence") or []:
            if isinstance(item, dict) and item.get("split", "dev") != "dev":
                raise ValueError("Evidence của proposer phải thuộc split dev")

    limit = max(0, min(3, int(max_cards)))
    cards = []
    for cluster in clusters[:limit]:
        events = []
        for item in cluster.get("evidence") or []:
            event = item.get("event") if isinstance(item, dict) else None
            if isinstance(event, dict):
                # Chỉ giữ các trường tóm tắt; bỏ mọi metadata khác của evaluator.
                events.append({key: event[key] for key in EVENT_FIELDS if key in event})
        cards.append({"key": cluster["key"], "count": len(cluster.get("task_ids") or []), "events": events})

    payload = {"split": "dev", "cards": cards, "config": _read_config(config_dir)}
    return [
        {"role": "system", "content": SYSTEM_MESSAGE},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)},
    ]


EVENT_FIELDS = ("suite", "passed", "attempt", "failed_tags")
TARGETS = {"edit_prompt": lambda t: t == "system_prompt.md",
           "add_memory": lambda t: t == "memory.jsonl",
           "add_skill": lambda t: bool(re.fullmatch(r"skills/[\w-]+\.md", t))}
SYSTEM_MESSAGE = (
    "You improve the configuration of a Python bugfix agent. The user message is JSON with failure "
    "cards summarised from dev traces and the current configuration (system prompt, skills, memory). "
    "Propose exactly one small change that addresses the most frequent repeated failure. Reply with one "
    "JSON object with exactly these fields: change_type (edit_prompt, add_skill or add_memory), "
    "target_file, content, target_cluster, hypothesis, predicted_delta_pp, predicted_token_change_pct."
)


def _read_config(config_dir: Path) -> dict:
    """Nội dung cấu hình snapshot theo đường dẫn tương đối, LF hóa."""
    config = {}
    paths = [config_dir / "system_prompt.md", *sorted((config_dir / "skills").glob("*.md")),
             config_dir / "memory.jsonl"]
    for path in paths:
        if path.is_file() and not path.is_symlink():
            config[path.relative_to(config_dir).as_posix()] = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return config


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir, out_dir = Path(base_dir), Path(out_dir)
    kind, target = proposal.change_type, proposal.target_file
    if kind not in TARGETS or not isinstance(target, str) or not TARGETS[kind](target):
        raise ValueError("Loại thay đổi hoặc tệp đích không hợp lệ")
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError(f"Thư mục ứng viên đã tồn tại: {out_dir}")
    if not isinstance(proposal.content, str) or not proposal.content.strip():
        raise ValueError("Thay đổi rỗng")

    source = base_dir / target
    before = source.read_text(encoding="utf-8").replace("\r\n", "\n") if source.is_file() else ""
    content = proposal.content.replace("\r\n", "\n")
    if kind == "edit_prompt":
        after = content
    elif kind == "add_skill":
        if source.exists():
            raise ValueError(f"Skill đã tồn tại: {target}")
        after = content
    else:  # add_memory
        lines = [line for line in content.strip().split("\n") if line.strip()]
        if not 1 <= len(lines) <= 5 or any(not isinstance(json.loads(line), dict) for line in lines):
            raise ValueError("Memory cần từ 1 đến 5 đối tượng JSON")
        prefix = before if not before or before.endswith("\n") else before + "\n"
        after = prefix + "\n".join(lines) + "\n"
    if after == before:
        raise ValueError("Thay đổi rỗng")

    # Mọi kiểm tra xong mới ghi, để lỗi không để lại thư mục dở dang.
    shutil.copytree(base_dir, out_dir, symlinks=True)
    target_path = out_dir / target
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with open(target_path, "w", encoding="utf-8", newline="") as handle:
        handle.write(after)
    (out_dir.parent.parent / "results").mkdir(parents=True, exist_ok=True)
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
