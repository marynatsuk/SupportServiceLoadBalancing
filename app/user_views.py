from flask import Blueprint, render_template, url_for, flash, redirect, request
from flask_login import login_required, current_user
from sqlalchemy.orm import joinedload
from sqlalchemy import desc

from werkzeug.security import generate_password_hash
import re, traceback, time

from . import db
from .models import (
    Worker, Task, TaskType, WorkerTask, Device, DeviceWorker,
    DeviceType, DeviceAttribute, Task_TaskType, TaskStatusEnum, TaskDetectionMethodEnum,
    WorkerTaskStatusEnum, DeviceStatusEnum, AssignmentStatusEnum
)
from .decorators import role_required
from .status_utils import predict_binary, predict_expert
from .worker_assign import choose_worker

user_views = Blueprint('user_views', __name__)

@user_views.route('/dashboard')
@login_required
@role_required('User')
def user_dashboard():
    my_tasks = (
        Task.query
        .filter_by(customer_id=current_user.worker_id)
        .order_by(desc(Task.created_at))
        .all()
    )
    status_options = list(TaskStatusEnum)

    return render_template(
        "user/user_dashboard.html",
        tasks=my_tasks,
        statuses=status_options,
        TaskStatusEnum=TaskStatusEnum,
        db=db, 
        WorkerTask=WorkerTask 
    )

@user_views.route('/cancel_request/<int:task_id>', methods=['POST'])
@login_required
def cancel_request(task_id):
    task_to_cancel = Task.query.get_or_404(task_id)

    if task_to_cancel.customer_id != current_user.worker_id:
        flash("Ви не можете скасувати цю заявку.", "danger")
    elif task_to_cancel.status in [TaskStatusEnum.CLOSED, TaskStatusEnum.CANCELLED]:
        flash("Цю заявку вже закрито або скасовано.", "info")
    else:
        try:
            task_to_cancel.status = TaskStatusEnum.CANCELLED
            
            current_assignment = task_to_cancel.current_assignment
            if current_assignment:
                current_assignment.status = WorkerTaskStatusEnum.CANCELLED 
                current_assignment.comment = f"Завдання скасовано замовником ({current_user.full_name})."
                
            db.session.commit()
            flash("Заявку успішно скасовано.", "success")
        except Exception as e:
            db.session.rollback()
            flash(f"Помилка при скасуванні заявки: {e}", "danger")
            
    return redirect(url_for('user_views.user_dashboard'))

@user_views.route('/profile', methods=['GET', 'POST'])
@login_required
@role_required('User')
def user_profile():
    user_to_update = db.session.get(Worker, current_user.worker_id)

    if request.method == 'POST':
        form_data = request.form
        errors = []
        updated = False

        
        new_phone = form_data.get('phone')
        if not re.match(r'^\+380\d{9}$', new_phone):
            errors.append('Номер телефону має бути у форматі +380XXXXXXXXX.')
        
        new_email = form_data.get('email')
        if new_email != user_to_update.email:
            if Worker.query.filter_by(email=new_email).first():
                errors.append('Цей email вже використовується іншим користувачем.')

        new_password = form_data.get('password')
        confirm_password = form_data.get('password2')
        if new_password:
            if new_password != confirm_password:
                errors.append('Паролі не співпадають.')
            elif len(new_password) < 7:
                errors.append('Новий пароль має містити щонайменше 7 символів.')

        if errors:
            for error in errors:
                flash(error, 'danger')
        else:
            if user_to_update.phone != new_phone:
                user_to_update.phone = new_phone
                updated = True
            
            if user_to_update.email != new_email:
                user_to_update.email = new_email
                updated = True

            if new_password:
                user_to_update.password_hash = generate_password_hash(new_password, method='pbkdf2:sha256')
                updated = True
            
            if updated:
                db.session.commit()
                flash('Ваші дані успішно оновлено!', 'success')
            else:
                flash('Ви не внесли жодних змін.', 'info')
        
        return redirect(url_for('user_views.user_profile'))

    return render_template("user/user_profile.html", user=current_user)


@user_views.route('/new_request', methods=['GET', 'POST'])
@login_required
@role_required('User')
def new_request():
    if request.method == 'POST':
        request_text = request.form.get('request_text')

        if not request_text or len(request_text.strip()) < 10:
            flash('Будь ласка, опишіть вашу проблему більш детально (мінімум 10 символів).', 'warning')
            return redirect(url_for('user_views.new_request'))

        try:
            start_total_time = time.perf_counter()
            
            start_nlp_time = time.perf_counter()
            binary_class_id, binary_confidence = predict_binary(request_text)

            if binary_class_id == 0:
                end_total_time = time.perf_counter() 
                
                print("--- ⏱️ PERFORMANCE LOG (new_request / REJECTED) ⏱️ ---")
                print(f"Час NLP (Воротар): {end_total_time - start_total_time:.6f} сек")
                print(f"Результат: Відхилено як 'Не ІТ-запит' (Впевненість: {binary_confidence:.2f})")
                print("--------------------------------------------------")
                
                flash(f"Вашу заявку не прийнято. Система розпізнала її як 'Не ІТ-запит'. (Впевненість: {binary_confidence:.2f})", "warning")
                return redirect(url_for('user_views.new_request'))


            predicted_type_id, _, probability = predict_expert(request_text)
            end_nlp_time = time.perf_counter()

            predicted_task_type = TaskType.query.get(predicted_type_id)
            
            if not predicted_task_type:
                 flash(f"Не вдалося розпізнати тип завдання (внутрішня помилка).", "danger")
                 return redirect(url_for('user_views.new_request'))

            new_task = Task(
                text=request_text.strip(),
                priority=predicted_task_type.priority, 
                customer_id=current_user.worker_id,
                status=TaskStatusEnum.NEW
            )
            db.session.add(new_task)
            db.session.flush() 

            new_task_type_link = Task_TaskType(
                task_id=new_task.id,
                tasktype_id=predicted_task_type.tasktype_id,
                detection_method=TaskDetectionMethodEnum.NLP_AUTO,
                probability=probability,
                assigned_by_id=None,
                is_active=True
            )
            db.session.add(new_task_type_link)

            start_assign_time = time.perf_counter() 
            assignment_result = choose_worker(task=new_task)
            end_assign_time = time.perf_counter() 
            print(assignment_result)

            if assignment_result:
                new_assignment = WorkerTask(
                    task_id=new_task.id,
                    worker_id=assignment_result['worker_id'],
                    assign_method=assignment_result['method'],
                    assigned_by_id=current_user.id, 
                    status=WorkerTaskStatusEnum.ACTIVE
                )
                db.session.add(new_assignment)
                flash_msg = "Вашу заявку прийнято та призначено виконавця!"
                flash_category = "success"
            else:
                flash_msg = "Вашу заявку прийнято, але не вдалося знайти виконавця. Зверніться до вашого менеджера."
                flash_category = "warning"
            
            start_commit_time = time.perf_counter()
            db.session.commit()
            end_commit_time = time.perf_counter()

            end_total_time = time.perf_counter()

            print("--- ⏱️ PERFORMANCE LOG (new_request / ACCEPTED) ⏱️ ---")
            print(f"Час NLP (Воротар + Експерт): {end_nlp_time - start_nlp_time:.6f} сек")
            print(f"Час розподілу (choose_worker): {end_assign_time - start_assign_time:.6f} сек")
            print(f"Час фіксації (db.commit):    {end_commit_time - start_commit_time:.6f} сек")
            print(f"---")
            print(f"ЗАГАЛЬНИЙ ЧАС ОБРОБКИ:   {end_total_time - start_total_time:.6f} сек")
            print("------------------------------------------")
            
            flash(flash_msg, flash_category)
            return redirect(url_for('user_views.user_dashboard'))

        except Exception as e:
            db.session.rollback()
            traceback.print_exc()
            flash(f"Сталася непередбачувана помилка при створенні заявки: {e}", "danger")

    return render_template("user/new_request.html")


@user_views.route('/my_devices')
@login_required
@role_required('User')
def user_devices():
    my_device_assignments = (
        DeviceWorker.query
        .filter_by(worker_id=current_user.worker_id)
        .options(
            joinedload(DeviceWorker.device).joinedload(Device.device_type)
        )
        .all()
    )
    
    return render_template(
        "user/user_devices.html", 
        assignments=my_device_assignments,
        DeviceStatusEnum=DeviceStatusEnum
    )


@user_views.route('/return_device/<int:device_worker_id>', methods=['POST'])
@login_required
@role_required('User')
def return_device(device_worker_id):
    assignment_to_return = DeviceWorker.query.get_or_404(device_worker_id)
    device = assignment_to_return.device

    if assignment_to_return.worker_id != current_user.worker_id:
        flash("Ви не можете повернути цей пристрій.", "danger")
        return redirect(url_for('user_views.user_devices'))

    if device.status != DeviceStatusEnum.IN_USE:
        flash(f"Пристрій '{device.name}' не має статусу 'In Use'. Повернення неможливе.", "warning")
        return redirect(url_for('user_views.user_devices'))

    return_task_type = TaskType.query.filter_by(name='Device Return').first()
    if not return_task_type:
        flash("Критична помилка: тип завдання 'DeviceReturn' не знайдено.", "danger")
        return redirect(url_for('user_views.user_devices'))

    try:
        device.status = DeviceStatusEnum.IN_TRANSIT

        task_text = (
            f"Завдання на повернення пристрою від користувача.\n"
            f"Пристрій: {device.name} (SN: {device.serial_number})\n"
            f"Користувач: {current_user.full_name}"
        )
        new_task = Task(
            text=task_text,
            priority=return_task_type.priority,
            customer_id=current_user.id,
            device_id=device.id
        )
        db.session.add(new_task)
        db.session.flush()

        new_task_type_link = Task_TaskType(
            task_id=new_task.id,
            tasktype_id=return_task_type.tasktype_id,
            detection_method=TaskDetectionMethodEnum.MANUAL_OVERRIDE,
            assigned_by_id=current_user.id
        )
        db.session.add(new_task_type_link)

        assignment_result = choose_worker(task=new_task)
        flash_msg = f"Ініційовано повернення пристрою '{device.name}'. Створено завдання для IT-відділу."
        flash_category = "success"
        if assignment_result:
            new_assignment = WorkerTask(
                task_id=new_task.id,
                worker_id=assignment_result['worker_id'],
                assign_method=assignment_result['method'],
                assigned_by_id=current_user.id,
                status=WorkerTaskStatusEnum.ACTIVE
            )
            db.session.add(new_assignment)
            flash_msg += " Завдання призначено."
        else:
            flash_msg = f"Ініційовано повернення пристрою '{device.name}', але не вдалося знайти виконавця. Зверніться до IT-відділу."
            flash_category = "warning"

        db.session.commit()
        flash(flash_msg, flash_category)

    except Exception as e:
        db.session.rollback()
        flash(f"Сталася помилка при ініціації повернення: {e}", "danger")
        traceback.print_exc()

    return redirect(url_for('user_views.user_devices'))

@user_views.route('/new_personal_device_request', methods=['GET', 'POST'])
@login_required
@role_required('User')
def new_personal_device_request():
    if request.method == 'POST':
        try:
            form_data = request.form
            device_type_id = form_data.get('device_type_id')
            justification = form_data.get('justification')

            if not device_type_id or not justification:
                flash("Будь ласка, оберіть тип пристрою та вкажіть обґрунтування.", "danger")
                return redirect(url_for('user_views.new_personal_device_request'))

            device_type = DeviceType.query.get(device_type_id)
            request_task_type = TaskType.query.filter_by(name='Device Management').first()
            if not request_task_type:
                flash("Критична помилка: тип завдання 'Device Request' не знайдено.", "danger")
                return redirect(url_for('user_views.new_personal_device_request'))

            desired_specs = []
            for key, value in form_data.items():
                if key.startswith('attr_') and value.strip():
                    attribute_id = int(key.split('_')[1])
                    attribute = DeviceAttribute.query.get(attribute_id)
                    if attribute:
                        desired_specs.append(f"- {attribute.name}: {value.strip()}")

            specs_text = "\n\n--- Бажані характеристики ---\n" + "\n".join(desired_specs) if desired_specs else ""
            task_text = (
                f"Запит на новий ОСОБИСТИЙ пристрій.\n"
                f"Тип пристрою: {device_type.name}.\n"
                f"Призначення: для працівника ID:{current_user.id} ({current_user.full_name}).\n\n"
                f"Обґрунтування: {justification}"
                f"{specs_text}"
            )

            new_task = Task(text=task_text, priority=request_task_type.priority, customer_id=current_user.id)
            db.session.add(new_task)
            db.session.flush()

            new_task_type_link = Task_TaskType(
                task_id=new_task.id,
                tasktype_id=request_task_type.tasktype_id,
                detection_method=TaskDetectionMethodEnum.MANUAL_OVERRIDE,
                assigned_by_id=current_user.id
            )
            db.session.add(new_task_type_link)

            assignment_result = choose_worker(task=new_task)
            flash_msg = "Заявку на новий пристрій успішно створено!"
            flash_category = "success"
            if assignment_result:
                new_assignment = WorkerTask(
                    task_id=new_task.id,
                    worker_id=assignment_result['worker_id'],
                    assign_method=assignment_result['method'],
                    assigned_by_id=current_user.id,
                    status=WorkerTaskStatusEnum.ACTIVE
                )
                db.session.add(new_assignment)
                flash_msg += " Виконавця призначено."
            else:
                flash_msg += " Не вдалося знайти виконавця. Зверніться до IT-відділу."
                flash_category = "warning"

            db.session.commit()
            flash(flash_msg, flash_category)
            return redirect(url_for('user_views.user_dashboard'))

        except Exception as e:
            db.session.rollback()
            flash(f"Сталася помилка при створенні заявки: {e}", "danger")
            traceback.print_exc()

    available_device_types = DeviceType.query.order_by(DeviceType.name).all()
    return render_template("user/new_personal_device_request.html", device_types=available_device_types)

@user_views.route('/request_repair/<int:device_id>', methods=['POST'])
@login_required
@role_required('User')
def request_repair(device_id):
    device_to_repair = Device.query.get_or_404(device_id)
    current_assignment = DeviceWorker.query.filter_by(
        device_id=device_id, worker_id=current_user.worker_id, status=AssignmentStatusEnum.ACTIVE
    ).first()

    if not current_assignment:
        flash("Ви не можете створити запит на ремонт для цього пристрою.", "danger")
        return redirect(url_for('user_views.user_devices'))
    if device_to_repair.status != DeviceStatusEnum.IN_USE:
        flash(f"Пристрій '{device_to_repair.name}' не має статусу 'In Use'.", "warning")
        return redirect(url_for('user_views.user_devices'))

    repair_task_type = TaskType.query.filter_by(name='Device Repair').first()
    if not repair_task_type:
        flash("Критична помилка: тип 'Device Repair' не знайдено.", "danger")
        return redirect(url_for('user_views.user_devices'))

    problem_description = request.form.get('problem_description')
    if not problem_description or len(problem_description.strip()) < 10:
         flash("Будь ласка, детально опишіть проблему (мін. 10 символів).", "warning")
         return redirect(url_for('user_views.user_devices'))

    try:
        calculated_priority = repair_task_type.priority
        

        task_text = (
            f"Запит на ремонт пристрою.\n"
            f"Пристрій: {device_to_repair.name} (SN: {device_to_repair.serial_number})\n"
            f"Користувач: {current_user.full_name}\n\n"
            f"Опис проблеми: {problem_description.strip()}"
        )
        
        if calculated_priority > repair_task_type.priority:
            task_text += "\n\n[!] УВАГА: Пріоритет підвищено через критичний стан техніки у відділі."

        new_task = Task(
            text=task_text,
            priority=calculated_priority, 
            customer_id=current_user.id,
            device_id=device_to_repair.id 
        )
        db.session.add(new_task)
        db.session.flush()

        new_task_type_link = Task_TaskType(
            task_id=new_task.id,
            tasktype_id=repair_task_type.tasktype_id,
            detection_method=TaskDetectionMethodEnum.MANUAL_OVERRIDE,
            assigned_by_id=current_user.id
        )
        db.session.add(new_task_type_link)

        assignment_result = choose_worker(task=new_task, ignore_max_load=(calculated_priority >= 4))
        
        flash_msg = f"Запит на ремонт пристрою '{device_to_repair.name}' створено."
        flash_category = "success"
        if assignment_result:
            new_assignment = WorkerTask(
                task_id=new_task.id,
                worker_id=assignment_result['worker_id'],
                assign_method=assignment_result['method'],
                assigned_by_id=current_user.id,
                status=WorkerTaskStatusEnum.ACTIVE
            )
            db.session.add(new_assignment)
            flash_msg += " Виконавця призначено."
        else:
            flash_msg += " Не вдалося знайти виконавця. Зверніться до IT-відділу."
            flash_category = "warning"

        db.session.commit()
        flash(flash_msg, flash_category)

    except Exception as e:
        db.session.rollback()
        flash(f"Сталася помилка при створенні запиту на ремонт: {e}", "danger")
        traceback.print_exc()

    return redirect(url_for('user_views.user_devices'))