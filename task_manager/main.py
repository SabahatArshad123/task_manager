from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, WebSocket
from database import Base, engine, SessionLocal
from sqlalchemy.orm import Session
from models import User, Task
from schemas import *
from auth import *
from dependencies import admin_only
from websocket_manager import manager
from datetime import datetime
import shutil
import time

Base.metadata.create_all(bind=engine)

app = FastAPI()

# ------------ CORS ------------
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------- Logging Middleware ------------
@app.middleware("http")
async def log_requests(request, call_next):
    start = time.time()
    response = await call_next(request)
    duration = round((time.time() - start) * 1000, 2)
    print(f"[{request.method}] {request.url.path} {response.status_code} {duration}ms")
    return response

# ---------- AUTH ----------
@app.post("/register", response_model=UserResponse)
def register(data: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(400, "Email already used")

    user = User(email=data.email, password=hash_password(data.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user

@app.post("/login")
def login(data: UserCreate, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == data.email).first()
    if not user or not verify_password(data.password, user.password):
        raise HTTPException(401, "Invalid credentials")

    token = create_token({"id": user.id})
    return {"token": token}

@app.get("/me", response_model=UserResponse)
def profile(user = Depends(get_current_user)):
    return user

@app.put("/me")
def update_profile(email: str, user = Depends(get_current_user), db: Session = Depends(get_db)):
    user.email = email
    db.commit()
    return {"message": "Profile updated"}

# -------- Admin Promote User --------
@app.post("/admin/promote/{user_id}")
def promote_user(user_id: int, admin = Depends(admin_only), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(404, "Not found")
    user.role = "admin"
    db.commit()
    return {"message": "User promoted"}

# -------- TASK CRUD --------
@app.post("/tasks/", response_model=TaskResponse)
async def create_task(task: TaskCreate, user = Depends(get_current_user), db: Session = Depends(get_db)):
    new_task = Task(**task.dict(), owner_id=user.id)
    db.add(new_task)
    db.commit()
    db.refresh(new_task)

    await manager.broadcast(f"New task created: {new_task.title}")

    return new_task

@app.get("/tasks/", response_model=list[TaskResponse])
def get_tasks(user = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(Task).filter(Task.owner_id == user.id).all()

@app.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task(task_id: int, user = Depends(get_current_user), db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id, Task.owner_id == user.id).first()
    if not task:
        raise HTTPException(404, "Task not found")
    return task

@app.put("/tasks/{task_id}")
async def update_task(task_id: int, data: TaskCreate, user = Depends(get_current_user), db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id, Task.owner_id == user.id).first()
    if not task:
        raise HTTPException(404, "Task not found")

    old_status = task.status

    for k, v in data.dict().items():
        setattr(task, k, v)

    db.commit()

    if old_status != task.status:
        await manager.broadcast(f"Task {task.id} status changed to {task.status}")

    return {"message": "Task updated"}

@app.delete("/tasks/{task_id}")
def delete_task(task_id: int, user = Depends(get_current_user), db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id, Task.owner_id == user.id).first()
    if not task:
        raise HTTPException(404, "Task not found")
    db.delete(task)
    db.commit()
    return {"message": "Task deleted"}

# -------- Filter Endpoints --------
@app.get("/tasks/status/{status}")
def filter_status(status: str, user = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(Task).filter(Task.status == status, Task.owner_id == user.id).all()

@app.get("/tasks/priority/{priority}")
def filter_priority(priority: str, user = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(Task).filter(Task.priority == priority, Task.owner_id == user.id).all()

@app.get("/admin/tasks/", dependencies=[Depends(admin_only)])
def admin_all_tasks(db: Session = Depends(get_db)):
    return db.query(Task).all()

# -------- File Upload --------
@app.post("/tasks/{task_id}/upload")
def upload_file(task_id: int, file: UploadFile = File(...), user = Depends(get_current_user), db: Session = Depends(get_db)):

    if file.content_type not in ["image/png", "image/jpeg", "application/pdf", "text/plain"]:
        raise HTTPException(400, "Invalid file type")

    if file.size and file.size > 5_000_000:
        raise HTTPException(400, "File too large")

    path = f"uploads/{task_id}_{file.filename}"
    with open(path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    task = db.query(Task).filter(Task.id == task_id, Task.owner_id == user.id).first()
    task.attachment_path = path
    db.commit()

    return {"message": "File uploaded"}

# -------- WebSocket --------
@app.websocket("/ws/notifications")
async def websocket_notifications(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except:
        manager.disconnect(websocket)
