from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete
from database.connection import SessionLocal
from database.models import User
from api.dependencies.auth import get_current_user
router=APIRouter(prefix="/api/users",tags=["Users"])
@router.delete("/me",status_code=204)
def delete_my_account(user=Depends(get_current_user)):
    with SessionLocal.begin() as session:
        row=session.get(User,user["id"])
        if row is None: raise HTTPException(404,detail="User not found.")
        session.delete(row)
    return Response(status_code=204)
