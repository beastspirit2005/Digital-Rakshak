from sqlalchemy import Column, String, Integer, Text, select
import logging
from infrastructure.db.session import Base
logger = logging.getLogger(__name__)

try:
    from pgvector.sqlalchemy import Vector
except ImportError:
    from sqlalchemy.types import UserDefinedType

    class Vector(UserDefinedType):
        def __init__(self, dim=None):
            self.dim = dim

        def get_col_spec(self, **kw):
            return f"vector({self.dim})" if self.dim else "vector"

        def bind_processor(self, dialect):
            def process(value):
                if value is None:
                    return None
                if isinstance(value, str):
                    return value
                if isinstance(value, (list, tuple)):
                    return "[" + ",".join(str(float(x)) for x in value) + "]"
                return str(value)

            return process

        def result_processor(self, dialect, coltype):
            def process(value):
                if isinstance(value, str) and value.startswith("[") and value.endswith("]"):
                    inner = value[1:-1].strip()
                    if not inner:
                        return []
                    try:
                        return [float(x) for x in inner.split(",")]
                    except ValueError:
                        return value
                return value

            return process


class RegulatoryGuideline(Base):
    __tablename__ = "regulatory_guidelines"
    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    source = Column(String, nullable=False)
    # Using all-MiniLM-L6-v2 which provides 384-dim embeddings
    embedding = Column(Vector(384))

class MistakeCorrection(Base):
    """
    Continuous Learning (RLHF) memory. Stores past cases that human investigators explicitly corrected.
    """
    __tablename__ = "mistake_corrections"
    id = Column(Integer, primary_key=True, autoincrement=True)
    original_scam_text = Column(Text, nullable=False)
    ai_original_decision = Column(Text, nullable=False)
    human_correction = Column(Text, nullable=False)
    embedding = Column(Vector(384))

class FraudPattern(Base):
    """
    Public API OSINT Fraud Data (e.g. from PhishTank, CERT-In, I4C).
    Stores known templates and scripts used by scammers.
    """
    __tablename__ = "fraud_patterns"
    id = Column(Integer, primary_key=True, autoincrement=True)
    pattern_name = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    embedding = Column(Vector(384))

import asyncio
try:
    from sentence_transformers import SentenceTransformer
except ImportError:
    SentenceTransformer = None

class KnowledgeBase:
    def __init__(self):
        self.model = None
        if SentenceTransformer:
            try:
                self.model = SentenceTransformer("all-MiniLM-L6-v2")
            except Exception as e:
                logger.warning(f"SentenceTransformer failed to initialize; using zero-vector fallback: {e}")
                self.model = None
        
    async def get_embedding(self, text: str) -> list[float]:
        try:
            if not self.model:
                logger.warning("SentenceTransformer not installed. Returning dummy embeddings.")
                return [0.0] * 384
            # Performance optimization: Offload CPU-heavy SentenceTransformer matrix multiplication
            # to worker thread pool to prevent blocking asyncio single-threaded event loop
            embedding = await asyncio.to_thread(self.model.encode, text)
            return embedding.tolist()
        except Exception as e:
            logger.error(f"Failed to generate SentenceTransformer embedding: {e}")
            return []

    async def search_relevant_laws(self, db_session, text: str, top_k: int = 2):
        vector = await self.get_embedding(text)
        if not vector:
            return []
            
        try:
            # Cosine distance: RegulatoryGuideline.embedding.cosine_distance(vector)
            stmt = select(RegulatoryGuideline).order_by(
                RegulatoryGuideline.embedding.cosine_distance(vector)
            ).limit(top_k)
            
            result = await db_session.execute(stmt)
            laws = result.scalars().all()
            return [{"title": law.title, "content": law.content, "source": law.source} for law in laws]
        except Exception as e:
            logger.error(f"Failed to search knowledge base (is pgvector extension created?): {e}")
            return []
            
    async def search_past_mistakes(self, db_session, text: str, top_k: int = 1):
        """
        RLHF: Find similar cases where the AI previously made a mistake and was corrected by a human.
        """
        vector = await self.get_embedding(text)
        if not vector:
            return []
            
        try:
            stmt = select(MistakeCorrection).order_by(
                MistakeCorrection.embedding.cosine_distance(vector)
            ).limit(top_k)
            
            result = await db_session.execute(stmt)
            mistakes = result.scalars().all()
            return [{"original_scam": m.original_scam_text, "ai_got_wrong": m.ai_original_decision, "human_correction": m.human_correction} for m in mistakes]
        except Exception as e:
            logger.error(f"Failed to search mistake corrections: {e}")
            return []

    async def search_fraud_patterns(self, db_session, text: str, top_k: int = 1):
        """
        Match incoming text against known public API fraud templates.
        """
        vector = await self.get_embedding(text)
        if not vector:
            return []
            
        try:
            stmt = select(FraudPattern).order_by(
                FraudPattern.embedding.cosine_distance(vector)
            ).limit(top_k)
            
            result = await db_session.execute(stmt)
            patterns = result.scalars().all()
            return [{"pattern": p.pattern_name, "description": p.description} for p in patterns]
        except Exception as e:
            logger.error(f"Failed to search fraud patterns: {e}")
            return []

    async def seed_knowledge_base(self, db_session):
        """
        Seeds the DB with mock RBI and IT Act laws if it's empty.
        """
        try:
            result = await db_session.execute(select(RegulatoryGuideline).limit(1))
            if result.scalar_one_or_none() is not None:
                return # Already seeded
                
            logger.info("Seeding pgvector Knowledge Base with RBI laws...")
            
            mock_laws = [
                {
                    "title": "RBI Guidelines on Digital Arrests",
                    "source": "RBI",
                    "content": "The Reserve Bank of India strictly advises that law enforcement agencies (CBI, Police, Customs) NEVER demand money transfers via RTGS/NEFT to 'safe accounts' over Skype or WhatsApp video calls. Any such demand is definitively a scam."
                },
                {
                    "title": "Section 66D IT Act",
                    "source": "IT Act 2000",
                    "content": "Cheating by personation by using computer resource. Any communication claiming to be a bank official requiring OTP for KYC update is fraudulent."
                }
            ]
            
            for law in mock_laws:
                embedding = await self.get_embedding(law["content"])
                if embedding:
                    db_session.add(RegulatoryGuideline(
                        title=law["title"],
                        source=law["source"],
                        content=law["content"],
                        embedding=embedding
                    ))
                    
            logger.info("Seeding pgvector Knowledge Base with Public Fraud Patterns...")
            mock_patterns = [
                {
                    "name": "CBI Digital Arrest Extortion",
                    "desc": "Scammer calls claiming a parcel in your name was intercepted by Customs containing MDMA drugs. They demand you join a Skype video call for a 'Digital Arrest' statement, then demand a refundable security deposit."
                },
                {
                    "name": "TRAI Mobile Disconnection",
                    "desc": "Automated IVR call claiming your mobile number will be blocked in 2 hours by TRAI due to illegal activities. Press 9 for customer care. Scammer then asks for Aadhaar and OTP."
                }
            ]
            for pattern in mock_patterns:
                embedding = await self.get_embedding(pattern["desc"])
                if embedding:
                    db_session.add(FraudPattern(
                        pattern_name=pattern["name"],
                        description=pattern["desc"],
                        embedding=embedding
                    ))

            await db_session.commit()
            logger.info("Knowledge Base Seeded successfully with Laws and Patterns.")
        except Exception as e:
            logger.error(f"Failed to seed knowledge base. Ensure 'CREATE EXTENSION IF NOT EXISTS vector;' was run: {e}")

    @staticmethod
    def compute_cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
        """Pure-Python normalized cosine similarity in [0.0, 1.0]."""
        if not vec_a or not vec_b or len(vec_a) != len(vec_b):
            return 0.0
        dot = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = sum(a * a for a in vec_a) ** 0.5
        norm_b = sum(b * b for b in vec_b) ** 0.5
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return round(max(0.0, min(1.0, dot / (norm_a * norm_b))), 4)

    async def match_similar_incidents(
        self,
        text: str,
        candidate_incidents: list[dict],
        *,
        exclude_case_id: str | None = None,
        threshold: float = 0.65,
        top_k: int = 5,
    ) -> list[dict]:
        """
        Matches a case narrative against candidate incidents using pgvector/SentenceTransformer
        cosine similarity (with deterministic token-Jaccard fallback if embeddings are unavailable).
        Excludes self-case IDs and enforces similarity threshold to prevent false attribution.
        """
        if not text or not candidate_incidents:
            return []

        query_vec = await self.get_embedding(text)
        use_vector = bool(query_vec and any(v != 0.0 for v in query_vec))
        q_tokens = {tok for tok in str(text).lower().split() if len(tok) > 2}

        matches: list[dict] = []
        for cand in candidate_incidents:
            cand_id = str(cand.get("case_id") or cand.get("id") or "")
            if exclude_case_id and cand_id == str(exclude_case_id):
                continue
            cand_text = str(cand.get("narrative") or cand.get("scam_text") or "").strip()
            if not cand_text:
                continue

            score = 0.0
            if cand.get("embedding") and use_vector:
                score = self.compute_cosine_similarity(query_vec, list(cand["embedding"]))
            elif use_vector:
                cand_vec = await self.get_embedding(cand_text)
                if cand_vec and any(v != 0.0 for v in cand_vec):
                    score = self.compute_cosine_similarity(query_vec, cand_vec)
            else:
                c_tokens = {tok for tok in cand_text.lower().split() if len(tok) > 2}
                union = q_tokens | c_tokens
                score = round(len(q_tokens & c_tokens) / len(union), 4) if union else 0.0

            if score >= threshold:
                matches.append({
                    "case_id": cand_id,
                    "similarity": score,
                    "lead_type": "ANALYTICAL_LEAD_ONLY",
                    "requires_corroboration": True,
                })

        matches.sort(key=lambda m: m["similarity"], reverse=True)
        return matches[:top_k]
