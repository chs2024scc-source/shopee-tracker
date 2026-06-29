"""
Tracker de Cliques — Afiliados Shopee
Versão: 1.0 — Produção
"""
import sqlite3
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Query, HTTPException
from fastapi.responses import RedirectResponse, JSONResponse

# ──────────────────────────────────────────────
# CONFIGURAÇÃO
# ──────────────────────────────────────────────
DB_PATH  = Path(__file__).parent / "clicks.db"
BASE_URL = "https://seu-tracker.railway.app"  # Troque pela sua URL em produção

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

app = FastAPI(
    title="Shopee Click Tracker",
    description="API de tracking de cliques para links de afiliados",
    version="1.0.0",
    docs_url="/docs",
)

# ──────────────────────────────────────────────
# BANCO DE DADOS
# ──────────────────────────────────────────────
@contextmanager
def get_db():
    """Context manager para conexão SQLite thread-safe."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Cria tabela de cliques se não existir."""
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clicks (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                offer_id   TEXT    NOT NULL,
                url        TEXT    NOT NULL,
                user_id    TEXT,
                timestamp  TEXT    NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_offer_id ON clicks (offer_id)
        """)
    log.info("Banco inicializado: %s", DB_PATH)


def registrar_clique(offer_id: str, url: str, user_id: str | None) -> None:
    """
    Salva clique no banco.
    Falha silenciosa — nunca bloqueia o redirect.
    """
    try:
        ts = datetime.now(timezone.utc).isoformat()
        with get_db() as conn:
            conn.execute(
                "INSERT INTO clicks (offer_id, url, user_id, timestamp) VALUES (?, ?, ?, ?)",
                (offer_id, url, user_id, ts),
            )
        log.info("CLIQUE | offer=%s user=%s", offer_id, user_id or "anon")
    except Exception as exc:
        log.error("ERRO ao registrar clique: %s", exc)


# ──────────────────────────────────────────────
# STARTUP
# ──────────────────────────────────────────────
@app.on_event("startup")
def startup():
    init_db()
    log.info("Tracker iniciado.")


# ──────────────────────────────────────────────
# ENDPOINTS
# ──────────────────────────────────────────────
@app.get("/r/{offer_id}", summary="Redirect com tracking")
async def redirect_com_tracking(
    offer_id: str,
    url: str = Query(..., description="URL de destino (Shopee)"),
    uid: str = Query(None, description="ID do usuário Telegram (opcional)"),
):
    """
    Registra o clique e redireciona para a URL de destino.

    - **offer_id**: identificador da oferta (ex: fone-jbl-001)
    - **url**: URL completa da Shopee
    - **uid**: ID do usuário Telegram (opcional)
    """
    url = url.strip()

    if not url:
        raise HTTPException(status_code=400, detail="Parâmetro 'url' não pode ser vazio.")

    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="URL inválida. Deve começar com http:// ou https://")

    registrar_clique(offer_id, url, uid)
    return RedirectResponse(url=url, status_code=302)


@app.get("/stats", summary="Top ofertas por cliques")
async def stats(limit: int = Query(10, ge=1, le=100)):
    """
    Retorna as ofertas com mais cliques.
    """
    with get_db() as conn:
        rows = conn.execute("""
            SELECT
                offer_id,
                COUNT(*)           AS total_cliques,
                COUNT(DISTINCT user_id) AS usuarios_unicos,
                MIN(timestamp)     AS primeiro_clique,
                MAX(timestamp)     AS ultimo_clique
            FROM clicks
            GROUP BY offer_id
            ORDER BY total_cliques DESC
            LIMIT ?
        """, (limit,)).fetchall()

    return JSONResponse({
        "top_ofertas": [dict(r) for r in rows],
        "total_ofertas_rastreadas": len(rows),
    })


@app.get("/stats/{offer_id}", summary="Detalhe de uma oferta")
async def stats_oferta(offer_id: str):
    """
    Retorna cliques detalhados de uma oferta específica.
    """
    with get_db() as conn:
        resumo = conn.execute("""
            SELECT
                offer_id,
                COUNT(*)                AS total_cliques,
                COUNT(DISTINCT user_id) AS usuarios_unicos,
                MIN(timestamp)          AS primeiro_clique,
                MAX(timestamp)          AS ultimo_clique
            FROM clicks
            WHERE offer_id = ?
            GROUP BY offer_id
        """, (offer_id,)).fetchone()

        if not resumo:
            raise HTTPException(status_code=404, detail=f"Oferta '{offer_id}' não encontrada.")

        ultimos = conn.execute("""
            SELECT id, user_id, timestamp
            FROM clicks
            WHERE offer_id = ?
            ORDER BY id DESC
            LIMIT 20
        """, (offer_id,)).fetchall()

    return JSONResponse({
        "resumo": dict(resumo),
        "ultimos_cliques": [dict(r) for r in ultimos],
    })


@app.get("/health", summary="Health check")
async def health():
    """Verifica se a API está no ar."""
    try:
        with get_db() as conn:
            total = conn.execute("SELECT COUNT(*) FROM clicks").fetchone()[0]
        return {"status": "ok", "total_cliques_registrados": total}
    except Exception as exc:
        return JSONResponse(status_code=503, content={"status": "erro", "detalhe": str(exc)})


@app.get("/", include_in_schema=False)
async def root():
    return {"mensagem": "Shopee Click Tracker online. Acesse /docs para a documentação."}
