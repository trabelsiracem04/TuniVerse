from fastapi import APIRouter
from app.api.v1.places import router as places_router
from app.api.v1.chat import router as chat_router

api_router = APIRouter()
api_router.include_router(places_router)
api_router.include_router(chat_router)
