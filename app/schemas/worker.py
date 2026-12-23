"""
The laptop worker's API (app/api/worker.py).

WorkerJob:     an upload the worker claimed: pasted text, or links to download its files
LeaseResponse: how long the worker may keep the job before it must renew
WorkerResult:  what the AI found, sent back by the worker
WorkerFailure: why the worker couldn't read an upload
EmbeddingTodo:  a job that needs a vector, and the text to make it from
JobEmbedding:   one vector sent back (exactly 768 numbers)
EmbeddingBatch: up to 20 of them in one request
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.ai.embeddings import DIMENSIONS


class WorkerFile(BaseModel):
    name: str
    url: str                    # a private S3 link that stops working after 10 minutes


class WorkerJob(BaseModel):
    id: int
    text: Optional[str] = None
    files: list[WorkerFile] = []
    lease_seconds: int


class LeaseResponse(BaseModel):
    lease_seconds: int


class WorkerResult(BaseModel):
    raw: str = Field(..., max_length=100_000)      # the model's JSON, exactly as it wrote it
    model: str = Field(..., max_length=50)
    prompt_version: str = Field(..., max_length=30)
    source_kind: Literal["images", "text", "pdf-text", "pdf-scan"]
    tokens_in: int = Field(..., ge=0)
    tokens_out: int = Field(..., ge=0)
    seconds: float = Field(..., ge=0)


class WorkerFailure(BaseModel):
    error: str = Field(..., min_length=1, max_length=500)


class EmbeddingTodo(BaseModel):
    job_id: int 
    text: str                   # made by the server (job_text), so it can check it again on save


class JobEmbedding(BaseModel):
    job_id : int 
    text : str = Field(...,max_length=20_500)               # title (200) + blank line + JD (20,000)
    model : str = Field(..., max_length=100)
    embedding: list[float] = Field(..., min_length=DIMENSIONS, max_length=DIMENSIONS)


class EmbeddingBatch(BaseModel):    
    items: list[JobEmbedding] = Field(...,max_length=20)            # the todo list never gives more than 20


class ChunkTodo(BaseModel):
    chunk_id: int
    text: str


class ChunkEmbedding(BaseModel):
    chunk_id: int
    model: str = Field(..., max_length=100)
    embedding: list[float] = Field(..., min_length=DIMENSIONS, max_length=DIMENSIONS)


class ChunkBatch(BaseModel):
    items: list[ChunkEmbedding] = Field(..., max_length=20)     # the todo list never gives more than 20

# ---------------------------------------------------------------- AI email drafts (Step 20 t4)
class DraftJob(BaseModel):
    """A draft the worker claimed: the job, and the resume pieces to write from ([c1] = the first)."""
    id: int
    title: str
    company: str
    jd: str
    pieces: list[dict]                  # {chunk_id, heading, text}, most relevant first


class DraftSentence(BaseModel):
    text: str = Field(max_length=1000)
    states_fact: bool


class DraftResult(BaseModel):
    """What the worker sends back: the model's sentences, the citations the worker worked out from
    embeddings, and its weak-match warnings. The server rebuilds the body and checks it again."""
    subject: str = Field(max_length=200)
    sentences: list[DraftSentence] = Field(min_length=1, max_length=40)
    sources: list[list[int]]            # per sentence, the piece numbers it cites
    weak: list[str] = Field(default=[], max_length=40)
    model: str = Field(max_length=50)
    seconds: float
