"""Pydantic data models exchanged between the stages of the RAG pipeline.

These follow section VI.4 of the subject. They are the contract between
the indexer, the retriever, the pipeline and the JSON files on disk.
"""

"""Pydantic data models exchanged between the stages of the RAG pipeline.

These follow section VI.4 of the subject. They are the contract between
the indexer, the retriever, the pipeline and the JSON files on disk.
"""

import uuid
from typing import List

from pydantic import BaseModel, Field


class MinimalSource(BaseModel):
    """One source: a file path plus a character span inside that file.

    Attributes:
        file_path: Path exactly as in the corpus, e.g. data/raw/vllm-0.10.1/...
        first_character_index: Start position (0-based, inclusive).
        last_character_index: End position (exclusive, Python slice style).
    """

    file_path: str
    first_character_index: int
    last_character_index: int

class Chunk(MinimalSource):
    """One piece of a file, with its address and its text."""

    text: str
    metadata: dict[str, str] = Field(default_factory=dict)

class UnansweredQuestion(BaseModel):
    """A question without a known answer.

    Attributes:
        question_id: Unique id. Generated automatically if not given.
        question: The question text.
    """

    question_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    question: str


class AnsweredQuestion(UnansweredQuestion):
    """A question with its ground-truth sources and answer.

    Attributes:
        sources: The correct source spans for this question.
        answer: The reference answer text.
    """

    sources: List[MinimalSource]
    answer: str


class RagDataset(BaseModel):
    """A dataset of RAG questions (answered or not)."""

    rag_questions: List[AnsweredQuestion | UnansweredQuestion]


class MinimalSearchResults(BaseModel):
    """The retrieved sources for one question.

    Attributes:
        question_id: Id of the question.
        question: The question text.
        retrieved_sources: Ranked list of sources, best first.
    """

    question_id: str
    question: str
    retrieved_sources: List[MinimalSource]


class MinimalAnswer(MinimalSearchResults):
    """Retrieved sources plus the generated answer."""

    answer: str


class StudentSearchResults(BaseModel):
    """Output of search_dataset.

    Attributes:
        search_results: One entry per question.
        k: How many results were requested per question.
    """

    search_results: List[MinimalSearchResults]
    k: int


class StudentSearchResultsAndAnswer(BaseModel):
    """Output of answer_dataset.

    Attributes:
        search_results: One entry per question, with an answer.
        k: How many results were requested per question.
    """

    search_results: List[MinimalAnswer]
    k: int
