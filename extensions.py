"""Shared Flask extension objects.

They are created here and connected to the app inside app.py.
Keeping them in their own file avoids circular imports.
"""
from flask_jwt_extended import JWTManager
from flask_migrate import Migrate
from flask_socketio import SocketIO
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
migrate = Migrate()
jwt = JWTManager()
socketio = SocketIO()
