from flask import Blueprint, render_template, request, flash, redirect, url_for, jsonify 
from flask_login import login_required, current_user
from .decorators import role_required 
import traceback

from .worker_assign import choose_worker

from .models import (
    Worker,WorkerDepartment, WorkerTaskType,
    Task, TaskType, WorkerTask, Device, DeviceWorker, DeviceDepartment,
    DeviceType, DeviceAttribute, Task_TaskType,
    WorkerStatusEnum, HistoryStatusEnum, TaskStatusEnum, TaskDetectionMethodEnum,
    WorkerTaskStatusEnum, WorkerTaskAssignmentMethodEnum, DeviceStatusEnum, AssignmentStatusEnum
)
from . import db
from sqlalchemy import asc, desc, func, case
from werkzeug.security import generate_password_hash
from datetime import datetime
from sqlalchemy.orm import joinedload
import re

manager_views = Blueprint('manager_views', __name__, template_folder='manager')

@manager_views.route('/dashboard', methods=['GET', 'POST'])
@login_required
@role_required('Manager') 
def manager_dashboard():
   
    assignments = (
        WorkerTask.query
        .join(WorkerTask.worker) 
        .join(WorkerTask.task) 
        .filter(Worker.manager_id == current_user.worker_id) 
        .options(
            joinedload(WorkerTask.worker), 
            joinedload(WorkerTask.task).joinedload(Task.customer) 
        )
        .order_by(
            case(
                (WorkerTask.status == WorkerTaskStatusEnum.ACTIVE, 0),
                else_=1
            ).asc(),           
            desc(Task.priority),
            asc(Task.created_at)
        )
        .all()
    )

    task_types_for_filter = TaskType.query.order_by(TaskType.name).all()
    status_options_for_filter = list(TaskStatusEnum)

    return render_template(
        "manager/manager_dashboard.html", 
        assignments=assignments,
        task_types=task_types_for_filter,
        statuses=status_options_for_filter
    )

@manager_views.route('/manager_new_requests', methods=['GET', 'POST'])
@login_required
@role_required('Manager') 
def manage_new_requests():

    assignments = (
        WorkerTask.query
        .join(WorkerTask.worker) 
        .filter(Worker.worker_id == current_user.worker_id,
                WorkerTask.status == WorkerTaskStatusEnum.ACTIVE) 
        .options(
            joinedload(WorkerTask.worker), 
            joinedload(WorkerTask.task).joinedload(Task.customer) 
        )
        .order_by(desc(WorkerTask.assigned_at))
        .all()
    )

    task_types_for_filter = TaskType.query.order_by(TaskType.name).all()
    status_options_for_filter = list(TaskStatusEnum)

    traceback.print_exc()

    return render_template(
        "manager/manage_new_requests.html", 
        assignments=assignments,
        task_types=task_types_for_filter,
        statuses=status_options_for_filter
    )

@manager_views.route('/request/<int:workertask_id>', methods=['GET', 'POST'])
@login_required
@role_required('Manager')
def edit_request(workertask_id):
    assignment = WorkerTask.query.get_or_404(workertask_id)
    task = assignment.task

    if request.method == 'POST':
        try:
            changes_made = False
            redirect_target_id = workertask_id

            new_tasktype_id = int(request.form.get("tasktype_id"))
            active_type_record = task.active_task_type_record
            
            type_has_changed = False
            if active_type_record:
                if active_type_record.tasktype_id != new_tasktype_id:
                    active_type_record.is_active = False
                    type_has_changed = True
            elif new_tasktype_id:
                type_has_changed = True

            if type_has_changed:
                new_type_link = Task_TaskType(
                    task_id=task.id,
                    tasktype_id=new_tasktype_id,
                    detection_method=TaskDetectionMethodEnum.MANUAL_OVERRIDE,
                    assigned_by_id=current_user.id,
                    is_active=True
                )
                db.session.add(new_type_link)
                changes_made = True

            new_worker_id = int(request.form.get("worker_id"))
            if assignment.worker_id != new_worker_id:
                assignment.status = WorkerTaskStatusEnum.REASSIGNED
                assignment.unassigned_at = datetime.utcnow()
                assignment.unassigned_by_id = current_user.id

                new_assignment = WorkerTask(
                    task_id=task.id,
                    worker_id=new_worker_id,
                    assigned_by_id=current_user.id,
                    assign_method=WorkerTaskAssignmentMethodEnum.MANUAL,
                    status=WorkerTaskStatusEnum.ACTIVE
                )
                db.session.add(new_assignment)
                changes_made = True
                
                db.session.flush() 
                redirect_target_id = new_assignment.id

            if changes_made:
                db.session.commit()
                flash("Зміни успішно збережено!", "success")
            else:
                flash("Ви не внесли жодних змін.", "info")

            return redirect(url_for("manager_views.edit_request", workertask_id=redirect_target_id))

        except Exception as e:
            db.session.rollback()
            traceback.print_exc()
            flash(f"Сталася помилка: {e}", "danger")
            return redirect(url_for("manager_views.edit_request", workertask_id=workertask_id))

    all_task_types = TaskType.query.order_by(TaskType.name).all()

    return render_template(
        "manager/edit_request.html",
        assignment=assignment,
        all_task_types=all_task_types
    )


@manager_views.route('/profile', methods=['GET', 'POST'])
@login_required
@role_required('Manager')
def manager_profile():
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
        
        return redirect(url_for('manager_views.manager_profile'))

    return render_template("manager/manager_profile.html", user=current_user)




@manager_views.route('/manage_workers')
@login_required
@role_required('Manager')
def manage_workers():
    subordinates_data = (
        db.session.query(Worker, func.count(WorkerTask.id).label('active_count'))
        .filter(Worker.manager_id == current_user.worker_id)
        .outerjoin(WorkerTask, (WorkerTask.worker_id == Worker.worker_id) & (WorkerTask.status == WorkerTaskStatusEnum.ACTIVE))
        .group_by(Worker.worker_id)
        .order_by(Worker.surname, Worker.name)
        .all()
    )
    
    task_types_for_filter = TaskType.query.order_by(TaskType.name).all()

    return render_template(
        "manager/manager_workers.html",
        subordinates_data=subordinates_data,
        task_types=task_types_for_filter,
        HistoryStatusEnum=HistoryStatusEnum
    )

@manager_views.route('/edit_worker/<int:user_id>', methods=['GET', 'POST'])
@login_required
@role_required('Manager')
def edit_worker_profile(user_id):
    worker_to_edit = Worker.query.get_or_404(user_id)

    if worker_to_edit.manager_id != current_user.worker_id:
        flash("Ви не маєте права редагувати профіль цього працівника.", "danger")
        return redirect(url_for('manager_views.manage_workers'))

    if request.method == 'POST':
        try:
            max_load_val = request.form.get('max_load')
            if max_load_val and max_load_val.strip():
                worker_to_edit.max_load = int(max_load_val)
            else:
                worker_to_edit.max_load = None 

            selected_ids = set(request.form.getlist('tasktypes', type=int))
            
            current_competencies = worker_to_edit.task_type_competencies.filter_by(status=HistoryStatusEnum.ACTIVE).all()
            current_ids = {c.tasktype_id for c in current_competencies}

            ids_to_remove = current_ids - selected_ids
            if ids_to_remove:
                WorkerTaskType.query.filter(
                    WorkerTaskType.worker_id == user_id,
                    WorkerTaskType.tasktype_id.in_(ids_to_remove),
                    WorkerTaskType.status == HistoryStatusEnum.ACTIVE
                ).update({
                    'status': HistoryStatusEnum.INACTIVE.name, 
                    'end_date': datetime.utcnow()
                }, synchronize_session=False)

            for type_id in selected_ids:
                expertise_val = int(request.form.get(f'expertise_{type_id}', 1))
                
                if expertise_val < 1: expertise_val = 1
                if expertise_val > 5: expertise_val = 5

                existing_comp = None
                for c in current_competencies:
                    if c.tasktype_id == type_id:
                        existing_comp = c
                        break
                
                if existing_comp:
                    if existing_comp.expertise != expertise_val:
                        existing_comp.expertise = expertise_val
                else:
                    new_competency = WorkerTaskType(
                        worker=worker_to_edit,
                        tasktype_id=type_id,
                        status=HistoryStatusEnum.ACTIVE,
                        expertise=expertise_val
                    )
                    db.session.add(new_competency)

            new_status = WorkerStatusEnum(request.form['worker_status'])
            unavailable_until_str = request.form.get("unavailable_until")
            
            if new_status == WorkerStatusEnum.ACTIVE:
                worker_to_edit.worker_status = WorkerStatusEnum.ACTIVE
                worker_to_edit.unavailable_until = None
            elif new_status == WorkerStatusEnum.ON_VACATION:
                if unavailable_until_str:
                    worker_to_edit.worker_status = WorkerStatusEnum.ON_VACATION
                    worker_to_edit.unavailable_until = datetime.strptime(unavailable_until_str, "%Y-%m-%d").date()
                else:
                    flash("Для статусу 'On Vacation' необхідно вказати дату.", "danger")
                    return redirect(url_for('manager_views.edit_worker_profile', user_id=user_id))
            else:
                worker_to_edit.worker_status = new_status
                worker_to_edit.unavailable_until = None
            
            db.session.commit()
            flash(f"Дані працівника {worker_to_edit.full_name} успішно оновлено!", "success")
            return redirect(url_for('manager_views.manage_workers'))

        except Exception as e:
            db.session.rollback()
            traceback.print_exc()
            flash(f"Сталася помилка при оновленні: {e}", "danger")

    all_task_types = TaskType.query.order_by(TaskType.name).all()
    
    active_competencies = worker_to_edit.task_type_competencies.filter_by(status=HistoryStatusEnum.ACTIVE).all()
    current_competency_map = {c.tasktype_id: c.expertise for c in active_competencies}
    
    status_options = list(WorkerStatusEnum)
    
    return render_template(
        "manager/edit_worker_profile.html",
        worker=worker_to_edit,
        all_task_types=all_task_types,
        current_competency_map=current_competency_map,
        status_options=status_options
    )


@manager_views.route('/manage_devices', methods=['GET', 'POST'])
@login_required
@role_required('Manager')
def manage_devices():
    manager_dept_record = current_user.current_department_record
    if not manager_dept_record:
        flash("Ваш відділ не налаштовано. Неможливо виконати дію.", "warning")
        return render_template("manager/manager_devices.html", personal_assignments=[], department_assignments=[], device_types=[])

    if request.method == 'POST':
        try:
            form_data = request.form
            device_type_id = form_data.get('device_type_id')
            justification = form_data.get('justification')

            if not device_type_id or not justification:
                flash("Будь ласка, заповніть поля 'Тип пристрою' та 'Обґрунтування'.", "danger")
                return redirect(url_for('manager_views.manage_devices'))

            device_type = DeviceType.query.get(device_type_id)
            request_task_type = TaskType.query.filter_by(name='Device Management').first()
            if not request_task_type:
                flash("Критична помилка: системний тип завдання 'Device Management' не знайдено.", "danger")
                return redirect(url_for('manager_views.manage_devices'))

            desired_specs = []
            for key, value in form_data.items():
                if key.startswith('attr_') and value.strip():
                    attribute_id = int(key.split('_')[1])
                    attribute = DeviceAttribute.query.get(attribute_id)
                    if attribute:
                        desired_specs.append(f"- {attribute.name}: {value.strip()}")

            specs_text = "\n\n--- Бажані характеристики ---\n" + "\n".join(desired_specs) if desired_specs else ""
            task_text = (
                f"Запит на новий пристрій для відділу '{current_user.current_department.name}'.\n"
                f"Тип пристрою: {device_type.name}.\n\n"
                f"Обґрунтування від менеджера: {justification}"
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
            print(new_task_type_link)
            db.session.add(new_task_type_link)
            
            assignment_result = choose_worker(task=new_task)
            
            if assignment_result:

                new_assignment = WorkerTask(
                    task_id=new_task.id,
                    worker_id=assignment_result['worker_id'],
                    assign_method=assignment_result['method'],
                    assigned_by_id=current_user.id, 
                    status=WorkerTaskStatusEnum.ACTIVE
                )
                db.session.add(new_assignment)
                flash("Заявку створено та автоматично призначено виконавця!", "success")
            else:
                flash("Заявку створено, але не вдалося автоматично знайти виконавця. Будь ласка, зверніться до адміністратора.", "warning")
            
            db.session.commit()
            traceback.print_exc()
            flash("Заявку на новий пристрій успішно створено!", "success")

        except Exception as e:
            db.session.rollback()
            traceback.print_exc()
            flash(f"Сталася помилка при створенні заявки: {e}", "danger")
            traceback.print_exc()

        return redirect(url_for('manager_views.manage_devices'))

    personal_assignments = DeviceWorker.query.filter(
        DeviceWorker.worker_id.in_([sub.id for sub in current_user.subordinates]),
        DeviceWorker.status == AssignmentStatusEnum.ACTIVE
    ).all()
    
    department_assignments = DeviceDepartment.query.filter(
        DeviceDepartment.department_id == manager_dept_record.department_id,
        DeviceDepartment.status == AssignmentStatusEnum.ACTIVE
    ).all()
    
    device_types = DeviceType.query.order_by(DeviceType.name).all()
    
    return render_template(
        "manager/manager_devices.html",
        personal_assignments=personal_assignments,
        department_assignments=department_assignments,
        device_types=device_types,
        subordinates=current_user.subordinates,
        DeviceStatusEnum=DeviceStatusEnum
    )


@manager_views.route('/return_department_device/<int:device_department_id>', methods=['POST'])
@login_required
@role_required('Manager')
def return_department_device(device_department_id):
    assignment_to_return = DeviceDepartment.query.get_or_404(device_department_id)
    device = assignment_to_return.device
    
    if assignment_to_return.department_id != current_user.current_department.department_id:
        flash("Ви не маєте права керувати пристроями цього відділу.", "danger")
        return redirect(url_for('manager_views.manage_devices'))

    if device.status != DeviceStatusEnum.IN_USE:
        flash(f"Пристрій '{device.name}' не має статусу 'In Use'. Повернення неможливе.", "warning")
        return redirect(url_for('manager_views.manage_devices'))
        
    return_task_type = TaskType.query.filter_by(name='Device Return').first()
    if not return_task_type:
        flash("Критична помилка: системний тип завдання 'DeviceReturn' не знайдено.", "danger")
        return redirect(url_for('manager_views.manage_devices'))

    try:
       
        device.status = DeviceStatusEnum.IN_TRANSIT

        task_text = (
            f"Завдання на повернення пристрою відділу.\n"
            f"Пристрій: {device.name} (SN: {device.serial_number})\n"
            f"Відділ: {assignment_to_return.department.name}\n"
            f"Ініційовано менеджером: {current_user.full_name}"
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
        if assignment_result:
            new_assignment = WorkerTask(
                task_id=new_task.id,
                worker_id=assignment_result['worker_id'],
                assign_method=assignment_result['method'],
                assigned_by_id=current_user.id,
                status=WorkerTaskStatusEnum.ACTIVE
            )
            db.session.add(new_assignment)
            flash_msg = f"Пристрій '{device.name}' відправлено на повернення. Завдання призначено."
        else:
            
            flash_msg = f"Пристрій '{device.name}' відправлено на повернення, але не вдалося знайти виконавця. Зверніться до адміністратора."
            flash_category = "warning"

        
        db.session.commit()
        flash(flash_msg, "success" if assignment_result else flash_category)

    except Exception as e:
        db.session.rollback()
        flash(f"Сталася помилка при ініціації повернення: {e}", "danger")
        traceback.print_exc()

    return redirect(url_for('manager_views.manage_devices'))

@manager_views.route('/request_department_device_repair/<int:device_id>', methods=['POST'])
@login_required
@role_required('Manager')
def request_department_device_repair(device_id):
    device_to_repair = Device.query.get_or_404(device_id)
    
    current_assignment = DeviceDepartment.query.filter_by(
        device_id=device_id, 
        department_id=current_user.current_department.department_id,
        status=AssignmentStatusEnum.ACTIVE
    ).first()

    if not current_assignment:
        flash("Цей пристрій не закріплено за вашим відділом.", "danger")
        return redirect(url_for('manager_views.manage_devices'))
    
    if device_to_repair.status != DeviceStatusEnum.IN_USE:
        flash(f"Пристрій '{device_to_repair.name}' не має статусу 'In Use'.", "warning")
        return redirect(url_for('manager_views.manage_devices'))

    repair_task_type = TaskType.query.filter_by(name='Device Repair').first()
    if not repair_task_type:
        flash("Тип завдання 'Device Repair' не знайдено.", "danger")
        return redirect(url_for('manager_views.manage_devices'))

    problem_description = request.form.get('problem_description')
    if not problem_description or len(problem_description.strip()) < 10:
         flash("Будь ласка, опишіть проблему (мін. 10 символів).", "warning")
         return redirect(url_for('manager_views.manage_devices'))

    try:
        calculated_priority = _calculate_priority_with_context(
            department_id=current_user.current_department.department_id,
            default_priority=repair_task_type.priority
        )

        task_text = (
            f"Запит на ремонт пристрою ВІДДІЛУ.\n"
            f"Пристрій: {device_to_repair.name} (SN: {device_to_repair.serial_number})\n"
            f"Відділ: {current_user.current_department.name}\n"
            f"Ініціатор: {current_user.full_name}\n\n"
            f"Опис проблеми: {problem_description.strip()}"
        )
        
        if calculated_priority > repair_task_type.priority:
            task_text += "\n\n[!] УВАГА: Високий пріоритет через критичний стан обладнання у відділі."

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
            flash_msg += " Не вдалося знайти виконавця. Зверніться до адміністратора."
            flash_category = "warning"

        db.session.commit()
        flash(flash_msg, flash_category)

    except Exception as e:
        db.session.rollback()
        flash(f"Помилка при створенні запиту: {e}", "danger")
        traceback.print_exc()

    return redirect(url_for('manager_views.manage_devices'))


def _calculate_priority_with_context(department_id, default_priority):
    try:
        dept_devices_query = db.session.query(Device.id).join(DeviceDepartment).filter(
            DeviceDepartment.department_id == department_id,
            DeviceDepartment.status == AssignmentStatusEnum.ACTIVE
        )
        
        worker_devices_query = db.session.query(Device.id).join(DeviceWorker).join(Worker).join(WorkerDepartment).filter(
            WorkerDepartment.department_id == department_id,
            WorkerDepartment.status == HistoryStatusEnum.ACTIVE,
            DeviceWorker.status == AssignmentStatusEnum.ACTIVE
        )
        
        all_device_ids = set(r[0] for r in dept_devices_query.union(worker_devices_query).all())
        
        if not all_device_ids:
            return default_priority

        total_devices = len(all_device_ids)
        
        broken_count = Device.query.filter(
            Device.id.in_(all_device_ids),
            Device.status == DeviceStatusEnum.UNDER_REPAIR
        ).count()

        broken_ratio = broken_count / total_devices
        
        print(f"--- АНАЛІЗ ПРІОРИТЕТУ ---")
        print(f"Відділ ID: {department_id}")
        print(f"Всього пристроїв: {total_devices}, Зламаних: {broken_count} ({broken_ratio:.1%})")

        if broken_ratio > 0.6:
            print(">>> ПРІОРИТЕТ ПІДВИЩЕНО ДО КРИТИЧНОГО (5)")
            return 5
        
        return default_priority

    except Exception as e:
        print(f"Помилка при розрахунку пріоритету: {e}")
        return default_priority
    

@manager_views.route('/api/workers_for_type/<int:tasktype_id>')
@login_required
@role_required('Manager')
def get_workers_for_type(tasktype_id):
    available_workers = (
        Worker.query
        .join(Worker.task_type_competencies)
        .filter(
            WorkerTaskType.tasktype_id == tasktype_id,
            WorkerTaskType.status == HistoryStatusEnum.ACTIVE,
            Worker.manager_id == current_user.worker_id
        ).all()
    )
    
    workers_list = [{'id': worker.worker_id, 'full_name': worker.full_name} for worker in available_workers]
    return jsonify(workers_list)