"""Train a LoRA adapter on 20 invented examples, on one T4. Runs on Kaggle only.

A T4 has no hardware for the bf16 number format. TRL turns bf16 on by itself unless it is told not
to, so it is switched off by name. The base weights are fp16 and the adapter's are fp32, because
fp16 training can't scale the gradients of fp16 weights.
"""

import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import torch
from datasets import Dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer, TrainerCallback
from trl import SFTConfig, SFTTrainer

from niyam_training.base_model import MODEL, REVISION
from niyam_training.invented_rules import TRAINING_SHA256, Example, sha256_of, training_examples

MAX_TOKENS = 1024
SETTINGS: dict[str, Any] = {
    "learning_rate": 2e-4,
    "num_train_epochs": 4,
    "per_device_train_batch_size": 1,
    "gradient_accumulation_steps": 4,
    "max_length": MAX_TOKENS,
    "lr_scheduler_type": "constant",
    "seed": 7,
}
LORA: dict[str, Any] = {
    "r": 16,
    "lora_alpha": 32,
    "lora_dropout": 0.0,
    "target_modules": [
        "q_proj",
        "k_proj",
        "v_proj",
        "o_proj",
        "gate_proj",
        "up_proj",
        "down_proj",
    ],
}


class RouteError(Exception):
    """Something isn't as this test needs it to be."""


def finite(number: float | None) -> float | None:
    """Return the number, or None for infinity and NaN, which JSON doesn't have."""
    return number if number is not None and math.isfinite(number) else None


class StepLog(TrainerCallback):  # type: ignore[misc]  # transformers isn't installed here
    """Keep the loss, the size of the gradient and the time of each step."""

    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []
        self._start = 0.0
        self._seconds = 0.0

    def on_step_begin(self, *_: object, **__: object) -> None:
        """Start the clock."""
        torch.cuda.synchronize()
        self._start = time.monotonic()

    def on_step_end(self, *_: object, **__: object) -> None:
        """Stop the clock."""
        torch.cuda.synchronize()
        self._seconds = time.monotonic() - self._start

    def on_log(
        self,
        args: object,
        state: Any,  # noqa: ANN401 - a class of transformers
        control: object,
        logs: dict[str, Any] | None = None,
        **_: object,
    ) -> None:
        """Keep one line for each step."""
        if logs and "loss" in logs:
            self.steps.append(
                {
                    "step": state.global_step,
                    "loss": finite(float(logs["loss"])),
                    # The first steps can overflow in fp16. They are then skipped, which is normal.
                    "grad_norm": finite(float(logs.get("grad_norm", math.nan))),
                    "seconds": round(self._seconds, 3),
                }
            )


def rows(examples: list[Example]) -> list[dict[str, Any]]:
    """Return the examples in TRL's form. The loss is computed on the completion only."""
    return [
        {
            "prompt": example.messages(),
            "completion": [{"role": "assistant", "content": example.answer}],
            "chat_template_kwargs": {"enable_thinking": False},
        }
        for example in examples
    ]


def check_lengths(tokenizer: Any, examples: list[Example]) -> int:  # noqa: ANN401
    """Return the most tokens in one example. Stop if any would be cut off."""
    longest = max(
        len(
            tokenizer.apply_chat_template(
                [*example.messages(), {"role": "assistant", "content": example.answer}],
                enable_thinking=False,
                tokenize=True,
                return_dict=True,
            )["input_ids"]
        )
        for example in examples
    )
    if longest > MAX_TOKENS:
        raise RouteError(f"An example has {longest} tokens. The limit is {MAX_TOKENS}.")
    return longest


def check_labels(tokenizer: Any, dataset: Any, examples: list[Example]) -> int:  # noqa: ANN401
    """Check what TRL prepared: the model's own prompt, and a loss on the answer only."""
    trained = 0
    for row, example in zip(dataset, examples, strict=True):
        prompt = tokenizer.apply_chat_template(
            example.messages(), enable_thinking=False, add_generation_prompt=True, tokenize=False
        )
        ignored = [token for token, label in zip(row["input_ids"], row["labels"]) if label == -100]  # noqa: B905
        learned = [label for label in row["labels"] if label != -100]
        if tokenizer.decode(ignored) != prompt:
            raise RouteError(f"{example.example_id}: the prompt isn't the one used for serving.")
        if tokenizer.decode(learned).strip() != f"{example.answer}<|im_end|>":
            raise RouteError(f"{example.example_id}: the loss isn't on the answer only.")
        trained += len(learned)
    return trained


def check_types(model: Any) -> dict[str, int]:  # noqa: ANN401
    """Check that the adapter is fp32, that the rest is fp16, and that only the adapter trains."""
    counts = {"adapter": 0, "base": 0}
    for name, weights in model.named_parameters():
        part, expected = ("adapter", torch.float32) if "lora_" in name else ("base", torch.float16)
        if weights.dtype != expected or weights.requires_grad != (part == "adapter"):
            raise RouteError(f"{name} is {weights.dtype}, trained: {weights.requires_grad}")
        counts[part] += weights.numel()
    return counts


def adapter_change(model: Any) -> float:  # noqa: ANN401
    """Return the size of the adapter's B matrices. They start at zero, so zero is no training."""
    total = sum(
        float(weights.detach().float().pow(2).sum())
        for name, weights in model.named_parameters()
        if "lora_B" in name
    )
    if not math.isfinite(total) or total == 0:
        raise RouteError(f"The adapter wasn't trained: its B matrices add up to {total}.")
    return math.sqrt(total)


def write_card(folder: Path, facts: dict[str, Any]) -> None:
    """Write the model card, and name the pinned base model in the adapter's settings (TRN-10)."""
    settings = folder / "adapter_config.json"
    config = json.loads(settings.read_text())
    config |= {"base_model_name_or_path": MODEL, "revision": REVISION}
    settings.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    (folder / "README.md").write_text(
        f"""\
---
base_model: {MODEL}
library_name: peft
license: apache-2.0
---

# A test adapter for Niyam. Don't use it.

It was trained on 20 invented rules of made-up libraries, to find out whether the training route
works. It says nothing about how good the model is, and it knows nothing about RBI's rules.

- Base model: `{MODEL}` at revision `{REVISION}`
- Training data: SHA-256 `{TRAINING_SHA256}`

```json
{json.dumps(facts, indent=2)}
```
"""
    )


def main(model_folder: Path, adapter_folder: Path, result: Path) -> None:
    """Train, check that something was learned, and save."""
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RouteError(f"One GPU is needed. PyTorch sees {torch.cuda.device_count()}.")
    examples = training_examples()
    if sha256_of(examples) != TRAINING_SHA256:
        raise RouteError("The training examples aren't the ones that were tested.")

    tokenizer = AutoTokenizer.from_pretrained(model_folder, trust_remote_code=False)
    longest = check_lengths(tokenizer, examples)
    model = AutoModelForCausalLM.from_pretrained(
        model_folder,
        dtype=torch.float16,
        trust_remote_code=False,
        use_safetensors=True,
        attn_implementation="sdpa",
    )
    model.config.use_cache = False
    log = StepLog()
    trainer = SFTTrainer(
        model=model,
        args=SFTConfig(
            output_dir=str(adapter_folder.parent / "trainer"),
            fp16=True,
            bf16=False,
            gradient_checkpointing=True,
            completion_only_loss=True,
            logging_steps=1,
            logging_nan_inf_filter=False,
            save_strategy="no",
            report_to="none",
            **SETTINGS,
        ),
        train_dataset=Dataset.from_list(rows(examples)),
        processing_class=tokenizer,
        peft_config=LoraConfig(task_type="CAUSAL_LM", bias="none", **LORA),
        callbacks=[log],
    )
    trained_tokens = check_labels(tokenizer, trainer.train_dataset, examples)
    parameters = check_types(trainer.model)

    torch.cuda.reset_peak_memory_stats()
    start = time.monotonic()
    trainer.train()
    seconds = time.monotonic() - start

    facts: dict[str, Any] = {
        "settings": SETTINGS | {"lora": LORA, "precision": "fp16, with the adapter in fp32"},
        "data_sha256": TRAINING_SHA256,
        "examples": len(examples),
        "longest_example_tokens": longest,
        "answer_tokens": trained_tokens,
        "parameters": parameters,
        "adapter_change": adapter_change(trainer.model),
        "seconds": round(seconds, 1),
        "steps": log.steps,
        "peak_gpu_memory_mib": {
            "allocated": round(torch.cuda.max_memory_allocated() / 2**20),
            "reserved": round(torch.cuda.max_memory_reserved() / 2**20),
        },
    }
    trainer.model.save_pretrained(
        adapter_folder, safe_serialization=True, save_embedding_layers=False
    )
    if not (adapter_folder / "adapter_model.safetensors").is_file():
        raise RouteError("The adapter wasn't saved as safetensors.")
    write_card(adapter_folder, facts)
    result.write_text(json.dumps(facts, allow_nan=False))
    for step in log.steps:
        print(step)


if __name__ == "__main__":
    main(*(Path(argument) for argument in sys.argv[1:4]))
