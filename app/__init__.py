from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_migrate import Migrate
from apscheduler.schedulers.background import BackgroundScheduler
from os import path


db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()

def create_app():
    app = Flask(__name__)
    
    app.config['SECRET_KEY'] = 'lqiefuvnlsdfvbuIU34FJVF'
    app.config['SQLALCHEMY_DATABASE_URI'] = 'postgresql://postgres:12345@localhost:5432/itportal'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['SQLALCHEMY_ECHO'] = False

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    
    login_manager.login_view = 'auth.login'
    login_manager.login_message = "Будь ласка, увійдіть, щоб отримати доступ до цієї сторінки."
    login_manager.login_message_category = "info"

    from .models import Worker
    from .admin_views import admin_views
    from .auth import auth
    from .manager_views import manager_views
    from .user_views import user_views
    from .worker_views import worker_views
    from .asset_views import asset_views
    from .scheduler import check_and_update_vacation_status

    app.register_blueprint(auth, url_prefix='/')
    app.register_blueprint(admin_views, url_prefix='/admin')
    app.register_blueprint(manager_views, url_prefix='/manager')
    app.register_blueprint(user_views, url_prefix='/user')
    app.register_blueprint(worker_views, url_prefix='/worker')
    app.register_blueprint(asset_views, url_prefix='/assets')

    @login_manager.user_loader
    def load_user(user_id):
        return Worker.query.get(int(user_id))

    with app.app_context():
        db.create_all()

    if not hasattr(app, 'scheduler'):
        app.scheduler = BackgroundScheduler(daemon=True)
        app.scheduler.add_job(check_and_update_vacation_status, 'cron', hour=3, minute=0, args=[app])
        app.scheduler.start()
        print("Планувальник завдань запущено.")

    return app
