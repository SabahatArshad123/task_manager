from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import Optional

class UserCreate(BaseModel):
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    id: int
    email: EmailStr
    role: str

    class Config:
        orm_mode = True

class TaskBase(BaseModel):
    title: str
    description: Optional[str]
    status: Optional[str] = "pending"
    priority: Optional[str] = "medium"
    due_date: Optional[datetime]

class TaskCreate(TaskBase):
    pass

class TaskResponse(TaskBase):
    id: int
    owner_id: int
    attachment_path: Optional[str]

    class Config:
        orm_mode = True
