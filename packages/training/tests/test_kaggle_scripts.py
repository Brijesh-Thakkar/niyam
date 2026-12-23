"""Rules for everything that runs on Kaggle. They read the parsed code, so comments don't count."""

import ast
import re
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1]
SCRIPTS = sorted((PACKAGE / "kaggle").glob("*.py"))
FILES = [*SCRIPTS, *sorted((PACKAGE / "src" / "niyam_training").glob("*.py"))]

ALLOWED_HOSTS = {"127.0.0.1", "pypi.org", "huggingface.co", "wheels.vllm.ai"}
LOCAL_NAMES = re.compile(r"\blocalhost\b|\b0\.0\.0\.0\b|(?<!\w)::(?!\w)|ngrok|cloudflared|gradio")
IP_ADDRESS = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")
RUNTIME_LOADING = re.compile("RUNTIME_LORA|load_lora|SERVER_DEV_MODE", re.IGNORECASE)


def strings(tree: ast.AST) -> Iterator[str]:
    """Give every string that isn't a docstring."""
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            yield node.value


def settings(tree: ast.AST) -> Iterator[tuple[str, ast.expr]]:
    """Give every name that gets a value: in a call, a dictionary or an assignment."""
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg:
            yield node.arg, node.value
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    yield key.value, value
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute):
                    yield target.attr, node.value
                elif isinstance(target, ast.Name):
                    yield target.id, node.value


def is_false(value: ast.expr) -> bool:
    return isinstance(value, ast.Constant) and value.value is False


def uses_bf16(tree: ast.AST) -> bool:
    """Find bf16 in any form. Only ``bf16=False`` is fine: TRL turns it on if it isn't named."""
    named = any("bf16" in name and not is_false(value) for name, value in settings(tree))
    used = any(
        "bfloat16" in (node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", ""))
        for node in ast.walk(tree)
    )
    options = any(re.search(r"^(bf16|bfloat16)$|--bf16", text) for text in strings(tree))
    return named or used or options


def trusts_remote_code(tree: ast.AST) -> bool:
    named = any("trust_remote" in name and not is_false(value) for name, value in settings(tree))
    return named or any("trust-remote-code" in text for text in strings(tree))


def loads_adapters_later(tree: ast.AST) -> bool:
    return any(RUNTIME_LOADING.search(text) for text in strings(tree))


def reaches_elsewhere(tree: ast.AST) -> bool:
    for text in strings(tree):
        hosts = set(re.findall(r"https?://([^/:\s]*)", text)) - {""}
        if hosts - ALLOWED_HOSTS or LOCAL_NAMES.search(text):
            return True
        if set(IP_ADDRESS.findall(text)) - {"127.0.0.1"}:
            return True
    return False


RULES: list[tuple[Callable[[ast.AST], bool], list[str]]] = [
    (
        uses_bf16,
        [
            "f(bf16=True)",
            "f(bf16=on)",
            "x = torch.bfloat16",
            "S = {'bf16': True}",
            "f(dtype='bfloat16')",
            "a.bf16 = True",
        ],
    ),
    (
        trusts_remote_code,
        [
            "f(trust_remote_code=True)",
            "f(trust_remote_code=yes)",
            "S = {'trust_remote_code': True}",
            "c = ['--trust-remote-code']",
        ],
    ),
    (
        loads_adapters_later,
        [
            "E = {'VLLM_ALLOW_RUNTIME_LORA_UPDATING': '1'}",
            "call(f'{url}/v1/load_lora_adapter')",
        ],
    ),
    (
        reaches_elsewhere,
        [
            "h = '0.0.0.0'",
            "h = 'localhost'",
            "h = '::'",
            "h = '10.0.0.4'",
            "u = 'https://example.com/x'",
            "u = f'http://example.com:{port}'",
        ],
    ),
]


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
@pytest.mark.parametrize("rule", [rule for rule, _ in RULES], ids=lambda rule: rule.__name__)
def test_the_rules_hold(path: Path, rule: Callable[[ast.AST], bool]) -> None:
    assert not rule(ast.parse(path.read_text()))


@pytest.mark.parametrize(
    ("rule", "code"), [(rule, code) for rule, codes in RULES for code in codes]
)
def test_the_rules_find_what_they_look_for(rule: Callable[[ast.AST], bool], code: str) -> None:
    assert rule(ast.parse(code))


def test_comments_and_false_are_fine() -> None:
    code = '"""Never bf16=True, trust_remote_code=True or 0.0.0.0."""\nf(bf16=False)  # bfloat16'

    assert not any(rule(ast.parse(code)) for rule, _ in RULES)


def test_the_settings_that_a_t4_needs() -> None:
    given = {
        name: ast.unparse(value)
        for name, value in settings(ast.parse((PACKAGE / "kaggle" / "train.py").read_text()))
    }
    expected = {
        "fp16": "True",
        "bf16": "False",
        "dtype": "torch.float16",
        "gradient_checkpointing": "True",
        "completion_only_loss": "True",
        "trust_remote_code": "False",
        "use_safetensors": "True",
        "learning_rate": "0.0002",
        "per_device_train_batch_size": "1",
        "r": "16",
        "MAX_TOKENS": "1024",
    }
    assert {name: given.get(name) for name in expected} == expected
    assert not [name for name in given if "4bit" in name or "quantization" in name]


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_older_python_can_read_it(path: Path) -> None:
    ast.parse(path.read_text(), feature_version=(3, 11))


def test_there_are_scripts() -> None:
    assert {path.stem for path in SCRIPTS} == {"download", "runner", "serve_and_check", "train"}
