"""Rotas REST (/api) conforme contracts/openapi.yaml. Dono: backend (T4)."""

from fastapi import APIRouter

from vibe_studio.api import areas, conversation, data, files, preview, projects, publishing, system

router = APIRouter(prefix="/api")
router.include_router(system.router)
router.include_router(areas.router)
router.include_router(projects.router)
router.include_router(conversation.router)
router.include_router(files.router)
router.include_router(data.router)
router.include_router(preview.router)
router.include_router(publishing.router)
