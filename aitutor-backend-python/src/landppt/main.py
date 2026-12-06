"""
Main FastAPI application entry point
"""

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
import asyncio
import logging

from .api.openai_compat import router as openai_router
from .api.landppt_api import router as landppt_router
from .api.database_api import router as database_router
from .api.global_master_template_api import router as template_api_router
from .api.config_api import router as config_router
from .api.image_api import router as image_router
from .api.teaching_api import router as teaching_router
from .api.lesson_prep_api import router as lesson_prep_router
from .api.internal_ai import router as internal_ai_router
from .api.weak_points_api import router as weak_points_router
from .m6.router import router as m6_router
from .adaptive_practice.router import router as adaptive_router

# LeapMind AI service routes
from .leapmind.api.ocr_process import router as leapmind_ocr_router
from .leapmind.api.ai_generate_stream import router as leapmind_ai_router

from .web import router as web_router
from .auth import auth_router, create_auth_middleware
from .database.database import init_db
from .database.create_default_template import ensure_default_templates_exist_first_time
from .m6.db import init_tables as m6_init_tables

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Disable SQLAlchemy verbose logging completely
logging.getLogger('sqlalchemy').setLevel(logging.WARNING)
logging.getLogger('sqlalchemy.engine').setLevel(logging.WARNING)
logging.getLogger('sqlalchemy.engine.Engine').setLevel(logging.WARNING)
logging.getLogger('sqlalchemy.pool').setLevel(logging.WARNING)
logging.getLogger('sqlalchemy.dialects').setLevel(logging.WARNING)

# Create FastAPI app
app = FastAPI(
    title="LandPPT API",
    description="AI-powered PPT generation platform with OpenAI-compatible API",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc"
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    """契约校验失败统一返回 400（profile-engine-contract.yaml 失败码）。"""
    return JSONResponse(
        status_code=400,
        content={"detail": "Contract validation failed", "errors": jsonable_encoder(exc.errors())},
    )


@app.on_event("startup")
async def startup_event():
    """Initialize database on startup"""
    try:
        logger.info("Initializing database...")
        await init_db()
        logger.info("Database initialized successfully")
        m6_init_tables()
        logger.info("M6 tables initialized successfully")

        # Always ensure example templates are imported.
        # The import is idempotent: templates that already exist (by name) are
        # skipped, so this is safe to run on every startup. Previously the import
        # only ran when the database file was first created, which left existing
        # deployments with only the single fallback default template and no way
        # to pick among the bundled template styles.
        template_ids = await ensure_default_templates_exist_first_time()
        if template_ids:
            logger.info(f"Template initialization completed. {len(template_ids)} templates available.")
        else:
            logger.warning("No templates available after initialization")

    except Exception as e:
        logger.error(f"Failed to initialize application: {e}")
        raise


@app.on_event("shutdown")
async def shutdown_event():
    """Clean up database connections on shutdown"""
    try:
        logger.info("Shutting down application...")
        logger.info("Application shutdown complete")
    except Exception as e:
        logger.error(f"Error during shutdown: {e}")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify actual origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add authentication middleware
auth_middleware = create_auth_middleware()
app.middleware("http")(auth_middleware)

# Include routers
app.include_router(auth_router, prefix="", tags=["Authentication"])
app.include_router(config_router, prefix="", tags=["Configuration Management"])
app.include_router(image_router, prefix="", tags=["Image Service"])

app.include_router(openai_router, prefix="/v1", tags=["OpenAI Compatible"])
app.include_router(landppt_router, prefix="/api", tags=["LandPPT API"])
app.include_router(teaching_router, tags=["M4 Teaching AI"])
app.include_router(template_api_router, tags=["Global Master Templates"])
app.include_router(database_router, tags=["Database Management"])
app.include_router(weak_points_router, tags=["Learning Analysis"])
app.include_router(web_router, prefix="", tags=["Web Interface"])
app.include_router(lesson_prep_router)
app.include_router(internal_ai_router)
app.include_router(adaptive_router)
app.include_router(m6_router, prefix="", tags=["M6 复习与画像"])

# LeapMind AI service routes
app.include_router(leapmind_ocr_router, prefix="", tags=["LeapMind AI Service"])
app.include_router(leapmind_ai_router, prefix="", tags=["LeapMind AI Service"])

# Mount static files
import os
static_dir = os.path.join(os.path.dirname(__file__), "web", "static")
app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Mount temp directory for image cache
temp_dir = os.path.join(os.getcwd(), "temp")
if os.path.exists(temp_dir):
    app.mount("/temp", StaticFiles(directory=temp_dir), name="temp")
    logger.info(f"Mounted temp directory: {temp_dir}")
else:
    logger.warning(f"Temp directory not found: {temp_dir}")

@app.get("/", response_class=HTMLResponse)
async def root():
    """Root endpoint - redirect to dashboard"""
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/dashboard", status_code=302)

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "service": "LandPPT API"}

if __name__ == "__main__":
    uvicorn.run(
        "src.landppt.main:app",
        host="0.0.0.0",
        port=8001,
        reload=True,
        log_level="info"
    )
