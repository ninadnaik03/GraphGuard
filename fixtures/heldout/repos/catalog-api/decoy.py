from fastapi import APIRouter

router = APIRouter(prefix="/books")

@router.get("/{id}")
def decoy_book(id: str):
    return {"id": id}
