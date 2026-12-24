"""Asks the writer for an answer. The evidence is data, and there are no tools (SEC-06, SEC-10)."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from niyam_answers.chat import WRITER_MODEL, ChatService, Message, Usage, ask, chat_body
from niyam_answers.draft import ANSWER_SCHEMA, BrokenDraftError, Draft, read_draft
from niyam_answers.prompts import WRITER, WRITER_RETRY
from niyam_answers.verifier import Passage


@dataclass(frozen=True)
class Request:
    """One question with its evidence."""

    question: str
    entity: str
    day: date
    passages: tuple[Passage, ...]

    def messages(self) -> list[Message]:
        """Write the prompt. JSON keeps the question and the paragraphs apart from each other.

        A quote mark or a bracket inside a text is escaped, so no text can end its own field.
        """
        data = {
            "institution": self.entity,
            "date": self.day.isoformat(),
            "question": self.question,
            "paragraphs": [
                {
                    "paragraph_id": one.label,
                    "headings": list(one.headings),
                    "text": one.text,
                }
                for one in self.passages
            ],
        }
        return [
            {"role": "system", "content": WRITER.text},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ]


@dataclass(frozen=True)
class Written:
    """One reply of the writer."""

    content: str
    draft: Draft | None
    problem: str
    """Why there is no draft, or empty."""


class Writer:
    """Writes drafts. Nothing that it returns has been checked."""

    def __init__(self, service: ChatService) -> None:
        """Use one service for every draft."""
        self._service = service

    def write(self, request: Request, usage: Usage) -> Written:
        """Ask for the first draft."""
        return self._ask(request.messages(), usage)

    def again(
        self,
        request: Request,
        before: Written,
        problems: Sequence[Mapping[str, object]],
        usage: Usage,
    ) -> Written:
        """Ask once more, with the exact reasons (ANS-10)."""
        data = json.dumps({"problems": list(problems)}, ensure_ascii=False)
        messages: list[Message] = [
            *request.messages(),
            {"role": "assistant", "content": before.content[:8_000] or "(nothing)"},
            {"role": "user", "content": f"{WRITER_RETRY.text}\n{data}"},
        ]
        return self._ask(messages, usage)

    def _ask(self, messages: Sequence[Message], usage: Usage) -> Written:
        body = chat_body(WRITER_MODEL, messages, ANSWER_SCHEMA, "answer")
        content = ask(self._service, WRITER_MODEL, body, usage)
        text = content if isinstance(content, str) else json.dumps(content or "")
        try:
            return Written(text, read_draft(content), "")
        except BrokenDraftError as error:
            return Written(text, None, str(error))


def write_unchecked(writer: Writer, request: Request, usage: Usage) -> Draft | None:
    """Return a draft that only has the right format, after one retry at most.

    This is what plain RAG gives. The product never shows it.
    """
    written = writer.write(request, usage)
    if written.draft is None:
        written = writer.again(request, written, [{"problem": written.problem}], usage)
    return written.draft
