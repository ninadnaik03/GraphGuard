from fastapi import FastAPI
from .routes import router as catalog

app = FastAPI()
app.include_router(catalog, prefix="/v2")
