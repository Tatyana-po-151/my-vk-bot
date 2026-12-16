import vk_api
from vk_api.longpoll import VkLongPoll, VkEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor
import csv
import json
import os
import time
import threading
from datetime import datetime

os.environ['TZ'] = 'Asia/Irkutsk'
time.tzset()

# ============ ��������� ============
TOKEN = "vk1.a.dXbMAD22QoV24KxhdN6CmsGK2K2VlN2c2rtWrTuF_eTkAFviLwswDgFUGxNd-YSJcdN2AX0ce0X-dC7KKYTVGTwa5RbWlCYjD71Thk3OU-zObZVitnA2cymn0JO6uKgMUh3XJJkKPpTfKzhE83eUcnXWZFGViVI8LNvbq8UHOOHTEceRvnJSpKHGdA1C6P0lC293FJ4E2XMF8yFBzDzz1Q"
MASTER_IDS = [754797024]  # ������ ���� ID
APPOINTMENTS_FILE = "appointments.csv"
SERVICES_FILE = "services.csv"
SCHEDULE_FILE = "schedule.csv"
ADDRESS_FILE = "address.txt"
BLOCKED_FILE = "blocked_slots.csv"
REMINDER_HOURS = 24      # �� ������� ����� ���������� �������
REMINDER_CHECK_MIN = 15  # ��� ����� ��������� ����������� (� �������)

# ============ ��������� ============
STATE_START = 'start'
STATE_AWAITING_SERVICE = 'awaiting_service'
STATE_AWAITING_DATE = 'awaiting_date'
STATE_AWAITING_TIME = 'awaiting_time'
STATE_AWAITING_NAME = 'awaiting_name'
STATE_AWAITING_PHONE = 'awaiting_phone'
STATE_IN_DIALOG = 'in_dialog'
STATE_MASTER_WAITING_HOURS = 'master_waiting_hours'
STATE_MASTER_WAITING_DAYOFF = 'master_waiting_dayoff'
STATE_MASTER_WAITING_BLOCK = 'master_waiting_block'
STATE_MASTER_WAITING_UNBLOCK = 'master_waiting_unblock'
STATE_M_BOOK_SERVICE = 'm_book_service'
STATE_M_BOOK_DATE = 'm_book_date'
STATE_M_BOOK_TIME = 'm_book_time'
STATE_M_BOOK_NAME = 'm_book_name'
STATE_M_BOOK_PHONE = 'm_book_phone'
STATE_MASTER_WAITING_MOVE = 'master_waiting_move'          # NEW: ������� ������
STATE_CLIENT_CANCEL_CHOICE = 'client_cancel_choice'         # NEW: ����� ������ �������
STATE_CLIENT_CANCEL_CONFIRM = 'client_cancel_confirm'       # NEW: ������������� ������

user_data = {}
master_schedule = {}
blocked_slots = set()
last_appointments = []
pending_questions = []
REMINDER_VK = None  # vk-������ ��� �������� ������ �����������

LOCK = threading.RLock()  # ����� ����������� � �������� ���� �� ������ � ����� ������������

# ============ ���� ============
def normalize_date(date_str):
    date_str = str(date_str).strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(date_str, fmt).strftime("%d.%m.%Y")
        except ValueError:
            continue
    parts = date_str.split('.')
    if len(parts) == 2 and len(parts[1]) == 2:
        try:
            return datetime.strptime(date_str + "." + str(datetime.now().year),
                                     "%d.%m.%Y").strftime("%d.%m.%Y")
        except ValueError:
            pass
    return None

def get_today():
    return datetime.strptime(datetime.now().strftime("%d.%m.%Y"), "%d.%m.%Y")

def vk_link(vk_id):
    if vk_id and str(vk_id).strip().isdigit():
        return f"https://vk.com/id{vk_id}"
    return None

def get_full_dt(row):
    """����+����� ������ ��� ������ datetime."""
    try:
        return datetime.strptime(f"{row[3].strip()} {row[4].strip()}", "%d.%m.%Y %H:%M")
    except (ValueError, IndexError, AttributeError):
        return None

# ============ ����� ============
def init_files():
    if not os.path.isfile(SERVICES_FILE):
        with open(SERVICES_FILE, 'w', newline='', encoding='utf-8-sig') as f:
            csv.writer(f, delimiter=';').writerow(['������', '����'])
    if not os.path.isfile(APPOINTMENTS_FILE):
        with open(APPOINTMENTS_FILE, 'w', newline='', encoding='utf-8-sig') as f:
            csv.writer(f, delimiter=';').writerow(
                ['���', '�������', '������', '����', '�����', 'ID ��', '������������', '���������'])

def get_address():
    if os.path.isfile(ADDRESS_FILE):
        with open(ADDRESS_FILE, 'r', encoding='utf-8') as f:
            return f.read().strip()
    return "����� ���� �� ������."

def save_address(addr):
    with open(ADDRESS_FILE, 'w', encoding='utf-8') as f:
        f.write(addr)

def load_schedule():
    global master_schedule
    master_schedule = {}
    if not os.path.isfile(SCHEDULE_FILE):
        with open(SCHEDULE_FILE, 'w', newline='', encoding='utf-8-sig') as f:
            csv.writer(f, delimiter=';').writerow(['����', '�����'])
        return
    with open(SCHEDULE_FILE, 'r', newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f, delimiter=';')
        try:
            next(reader)
        except StopIteration:
            return
        for row in reader:
            if len(row) < 2:
                continue
            norm_date = normalize_date(row[0])
            time_str = row[1].strip()
            if not norm_date:
                print("��������� ������ � �������� �����:", row[0])
                continue
            if norm_date not in master_schedule:
                master_schedule[norm_date] = []
            if time_str and time_str not in master_schedule[norm_date]:
                master_schedule[norm_date].append(time_str)
    for date_str in master_schedule:
        master_schedule[date_str] = sorted(set(master_schedule[date_str]))

def save_schedule_to_file():
    with open(SCHEDULE_FILE, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(['����', '�����'])
        for date_str, times in master_schedule.items():
            for t in times:
                writer.writerow([date_str, t])

def load_blocked_slots():
    global blocked_slots
    blocked_slots = set()
    if not os.path.isfile(BLOCKED_FILE):
        return
    with open(BLOCKED_FILE, 'r', newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f, delimiter=';')
        for row in reader:
            if len(row) >= 2:
                d = normalize_date(row[0])
                t = row[1].strip()
                if d and t:
                    blocked_slots.add((d, t))

def save_blocked_slots():
    with open(BLOCKED_FILE, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f, delimiter=';')
        for d, t in sorted(blocked_slots):
            writer.writerow([d, t])

def add_day_off(date_str):
    if date_str in master_schedule:
        del master_schedule[date_str]
        save_schedule_to_file()
        global blocked_slots
        blocked_slots = {(d, t) for d, t in blocked_slots if d != date_str}
        save_blocked_slots()
        return True
    return False

def clear_schedule():
    global master_schedule
    master_schedule = {}
    save_schedule_to_file()

def get_schedule_list():
    if not master_schedule:
        return "������ ���� �� �����."
    lines = ["������:"]
    for date_str in sorted(master_schedule.keys(), key=lambda x: datetime.strptime(x, "%d.%m.%Y")):
        lines.append(f"{date_str}: {', '.join(master_schedule[date_str])}")
    return "\n".join(lines)

def cleanup_past_dates():
    global master_schedule, blocked_slots
    today_obj = get_today()
    removed = []
    for date_str in list(master_schedule.keys()):
        try:
            if datetime.strptime(date_str, "%d.%m.%Y") < today_obj:
                del master_schedule[date_str]
                removed.append(date_str)
        except ValueError:
            continue
    old_blocked = set(blocked_slots)
    blocked_slots = {(d, t) for d, t in blocked_slots if d in master_schedule}
    if removed:
        save_schedule_to_file()
        print("�����������: ������� ��������� ����:", ", ".join(removed))
    if old_blocked != blocked_slots:
        save_blocked_slots()
    return removed

def cleanup_past_appointments():
    """������� ������ �������� � ���������� ������. ���������� ��� ������� ����."""
    with LOCK:
        rows = read_appointments()
        today_obj = get_today()
        kept = []
        removed = 0
        for row in rows:
            try:
                if datetime.strptime(row[3], "%d.%m.%Y") >= today_obj:
                    kept.append(row)
                else:
                    removed += 1
            except (ValueError, IndexError):
                kept.append(row)
        if removed:
            rewrite_appointments(kept)
            print(f"�����������: ������� ������� � ���������� ������: {removed}")
        return removed

# ============ ������ ============
def get_services():
    services = []
    with open(SERVICES_FILE, 'r', newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f, delimiter=';')
        try:
            next(reader)
        except StopIteration:
            return services
        for row in reader:
            if len(row) >= 2:
                services.append({"name": row[0], "price": row[1]})
    return services

def add_service(name, price):
    with open(SERVICES_FILE, 'a', newline='', encoding='utf-8-sig') as f:
        csv.writer(f, delimiter=';').writerow([name, price])

def delete_service(name):
    services = get_services()
    new_services = [s for s in services if s['name'].lower() != name.lower()]
    with open(SERVICES_FILE, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f, delimiter=';')
        writer.writerow(['������', '����'])
        for s in new_services:
            writer.writerow([s['name'], s['price']])
    return len(services) != len(new_services)

# ============ ������ ============
def get_busy_times(date_str):
    busy = []
    if not os.path.isfile(APPOINTMENTS_FILE):
        return busy
    with open(APPOINTMENTS_FILE, 'r', newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f, delimiter=';')
        try:
            next(reader)
        except StopIteration:
            return busy
        for row in reader:
            if len(row) >= 5 and row[3] == date_str:
                busy.append(row[4])
    return busy

def get_free_times(date_str):
    if date_str not in master_schedule:
        return []
    busy = get_busy_times(date_str)
    now = datetime.now()
    free = [t for t in master_schedule[date_str]
            if t not in busy and (date_str, t) not in blocked_slots]
    if date_str == now.strftime("%d.%m.%Y"):
        free = [t for t in free
                if datetime.strptime(t, "%H:%M") > now]
    return free

def save_appointment(data):
    with LOCK:
        vk_id = data.get('vk_id', '')
        with open(APPOINTMENTS_FILE, 'a', newline='', encoding='utf-8-sig') as f:
            csv.writer(f, delimiter=';').writerow(
                [data['name'], data['phone'], data['service'], data['date'], data['time'], vk_id, '', ''])

def read_appointments():
    rows = []
    if not os.path.isfile(APPOINTMENTS_FILE):
        return rows
    with open(APPOINTMENTS_FILE, 'r', newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f, delimiter=';')
        try:
            next(reader)
        except StopIteration:
            return rows
        for row in reader:
            while len(row) < 8:
                row.append('')
            rows.append(row)
    return rows

def rewrite_appointments(rows):
    with LOCK:
        with open(APPOINTMENTS_FILE, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f, delimiter=';')
            writer.writerow(['���', '�������', '������', '����', '�����', 'ID ��', '������������', '���������'])
            for row in rows:
                while len(row) < 8:
                    row.append('')
                writer.writerow(row)

def sort_appointments(rows):
    def key(row):
        try:
            d = datetime.strptime(row[3], "%d.%m.%Y")
        except (ValueError, IndexError):
            d = datetime.max
        try:
            t = datetime.strptime(row[4].strip(), "%H:%M")
        except (ValueError, IndexError):
            t = datetime.min
        return (d, t)
    return sorted(rows, key=key)

def cancel_appointment(date_str, time_str):
    with LOCK:
        rows = read_appointments()
        new_rows = [r for r in rows if not (len(r) >= 5 and r[3] == date_str and r[4] == time_str)]
        if len(rows) == len(new_rows):
            return False
        rewrite_appointments(new_rows)
        return True

def delete_appointment_by_index(idx):
    global last_appointments
    if not (1 <= idx <= len(last_appointments)):
        return None
    row = last_appointments[idx - 1]
    if cancel_appointment(row[3], row[4]):
        return row
    return None

def move_appointment(idx, new_date, new_time):
    """��������� ������ �� ������ last_appointments �� ����� ����/�����."""
    global last_appointments
    if not (1 <= idx <= len(last_appointments)):
        return None
    row = last_appointments[idx - 1]
    with LOCK:
        rows = read_appointments()
        for r in rows:
            if r[3] == row[3] and r[4] == row[4] and r[0] == row[0]:
                r[3] = new_date
                r[4] = new_time
                r[6] = ''  # ���������� �������������
                r[7] = ''  # ���������� �����������
                rewrite_appointments(rows)
                return r
    return None

# ============ ����������� (������� �����) ============
def run_reminders_once():
    """���������� ����������� �� �������, ������� ��������� � ��������� REMINDER_HOURS �����."""
    global REMINDER_VK
    if REMINDER_VK is None:
        return
    to_send = []
    with LOCK:
        rows = read_appointments()
        changed = False
        now = datetime.now()
        for row in rows:
            appt_dt = get_full_dt(row)
            if not appt_dt or appt_dt < now:
                continue
            diff_h = (appt_dt - now).total_seconds() / 3600
            if diff_h > REMINDER_HOURS:
                continue
            vk_id = row[5].strip() if len(row) > 5 else ''
            if not vk_id.isdigit():
                continue  # ������ ��� ID �� (������� �������) � ����������� �� ���������
            if row[7] == '��':
                continue  # ����������� ��� ����������
            row[7] = '��'
            changed = True
            to_send.append((int(vk_id), row))
        if changed:
            rewrite_appointments(rows)
    for uid_, row in to_send:
        addr = get_address()
        status = "�� ������������ ?" if row[6] == '��' else \
                 "�������� �+�, ����� �����������, ��� ��� �����, ����� ��������."
        send(REMINDER_VK, uid_,
             f"{row[0]}, ���������� � ����� ������!\n"
             f"������: {row[2]}\n�����: {row[3]} � {row[4]}\n�����: {addr}\n\n{status}",
             kb_client_confirm())

def reminders_loop():
    time.sleep(15)  # ��� ���� ����������
    last_cleanup_day = ''
    while True:
        try:
            run_reminders_once()
        except Exception as e:
            print("������ �����������:", e)
        today_str = datetime.now().strftime("%d.%m.%Y")
        if today_str != last_cleanup_day:
            try:
                cleanup_past_dates()
                cleanup_past_appointments()
                last_cleanup_day = today_str
            except Exception as e:
                print("������ ������� �������:", e)
        time.sleep(REMINDER_CHECK_MIN * 60)

# ============ ������� ����� ============
def block_slot(date_str, time_str):
    if date_str not in master_schedule or time_str not in master_schedule[date_str]:
        return False
    blocked_slots.add((date_str, time_str))
    save_blocked_slots()
    return True

def unblock_slot(date_str, time_str):
    if (date_str, time_str) not in blocked_slots:
        return False
    blocked_slots.discard((date_str, time_str))
    save_blocked_slots()
    return True

def get_blocked_list():
    if not blocked_slots:
        return None
    lines = ["������� �����:"]
    for d, t in sorted(blocked_slots, key=lambda x: (datetime.strptime(x[0], "%d.%m.%Y"), x[1])):
        lines.append(f"{d} {t}")
    return "\n".join(lines)

# ============ ��������� ���� ============
def get_free_dates_list():
    today_obj = get_today()
    valid_dates = []
    for date_str in master_schedule.keys():
        try:
            date_obj = datetime.strptime(date_str, "%d.%m.%Y")
        except ValueError:
            continue
        if date_obj < today_obj:
            continue
        if get_free_times(date_str):
            valid_dates.append(date_str)
    valid_dates.sort(key=lambda x: datetime.strptime(x, "%d.%m.%Y"))
    return valid_dates

def build_dates_message():
    dates = get_free_dates_list()
    if not dates:
        return None
    text = "��������� ����:\n" + ",\n".join(dates)
    text += "\n\n�������� ������ ���� �������, ��������: 05.12.2026 (��� 5.12)"
    return text

def kb_cancel_only():
    kb = VkKeyboard(one_time=False)
    kb.add_button("������", color=VkKeyboardColor.NEGATIVE)
    return kb

def kb_client_confirm():
    kb = VkKeyboard(one_time=False)
    kb.add_button("+", color=VkKeyboardColor.POSITIVE)
    kb.add_button("�� �����", color=VkKeyboardColor.NEGATIVE)
    return kb

# ============ ���������� ============
def kb_main():
    kb = VkKeyboard(one_time=False)
    kb.add_button("����������", color=VkKeyboardColor.POSITIVE)
    kb.add_button("�����", color=VkKeyboardColor.PRIMARY)
    kb.add_line()
    kb.add_button("�����", color=VkKeyboardColor.SECONDARY)
    kb.add_button("������ �������", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("�������� ������", color=VkKeyboardColor.NEGATIVE)
    return kb

def kb_master_main():
    kb = VkKeyboard(one_time=False)
    kb.add_button("��� ������", color=VkKeyboardColor.PRIMARY)
    kb.add_button("�������� �������", color=VkKeyboardColor.POSITIVE)
    kb.add_line()
    kb.add_button("������ ������", color=VkKeyboardColor.SECONDARY)
    kb.add_button("������", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("��������", color=VkKeyboardColor.NEGATIVE)
    kb.add_button("������ ����", color=VkKeyboardColor.NEGATIVE)
    kb.add_line()
    kb.add_button("������� ����", color=VkKeyboardColor.SECONDARY)
    kb.add_button("������� �����", color=VkKeyboardColor.SECONDARY)
    kb.add_line()
    kb.add_button("������", color=VkKeyboardColor.SECONDARY)
    kb.add_button("�������", color=VkKeyboardColor.PRIMARY)
    kb.add_line()
    kb.add_button("�������� ������", color=VkKeyboardColor.NEGATIVE)
    return kb

def kb_services(services):
    kb = VkKeyboard(one_time=False)
    for i, s in enumerate(services):
        label = f"{s['name'][:20]} ({s['price']}�)"
        kb.add_button(label, payload={'service': s['name']})
        if (i + 1) % 3 == 0:
            kb.add_line()
    if len(services) % 3 != 0:
        kb.add_line()
    kb.add_button("������", color=VkKeyboardColor.NEGATIVE)
    return kb

def kb_times(date_str):
    free = get_free_times(date_str)
    if not free:
        return None
    free = free[:12]
    kb = VkKeyboard(one_time=False)
    for i, t in enumerate(free):
        kb.add_button(t, payload={'time': t})
        if (i + 1) % 3 == 0:
            kb.add_line()
    if len(free) % 3 != 0:
        kb.add_line()
    kb.add_button("������", color=VkKeyboardColor.NEGATIVE)
    return kb

# ============ �������� ============
def send(vk, user_id, text, kb=None, forward_messages=None):
    for attempt in range(3):
        try:
            params = dict(user_id=user_id, message=text, random_id=0)
            if kb:
                params["keyboard"] = kb.get_keyboard()
            if forward_messages:
                params["forward_messages"] = forward_messages
            vk.messages.send(**params)
            return
        except Exception as e:
            print(f"������ �������� (������� {attempt + 1}):", e)
            time.sleep(2)
    print("��������� ��� � �� ����:", text[:50])

# ============ ��Ȩ� ��������� � ���������������� ============
def listen_events(vk_session):
    longpoll = VkLongPoll(vk_session)
    while True:
        try:
            for event in longpoll.listen():
                yield event
        except Exception as e:
            print("������ ����������, ���������������:", e)
            time.sleep(3)
            longpoll = VkLongPoll(vk_session)

# ============ ������� ������� ============
def parse_schedule_input(raw_text):
    result = {}
    items = raw_text.split(',')
    for item in items:
        parts = item.strip().replace(':', ' ').split()
        if not parts:
            continue
        norm_date = normalize_date(parts[0])
        if not norm_date:
            continue
        try:
            if len(parts) >= 3:
                start_h = int(parts[1])
                end_h = int(parts[2])
                if end_h < start_h:
                    continue
                slots = [f"{h:02d}:00" for h in range(start_h, end_h + 1, 2)]
            elif len(parts) == 2:
                slots = [f"{int(parts[1]):02d}:00"]
            else:
                continue
        except (ValueError, IndexError):
            continue
        if norm_date not in result:
            result[norm_date] = []
        result[norm_date].extend(slots)
    return result if result else None

# ============ ������� "���� �����" ============
def parse_date_time(raw_text):
    parts = raw_text.replace(':', ' ').split()
    if not parts:
        return None, None
    date_str = normalize_date(parts[0])
    if not date_str:
        return None, None
    if len(parts) < 2:
        return date_str, None
    t = parts[1]
    if t.isdigit() and len(t) <= 2:
        t = f"{int(t):02d}:00"
    elif t.isdigit() and len(t) == 4:
        t = f"{t[:2]}:{t[2:]}"
    try:
        datetime.strptime(t, "%H:%M")
    except ValueError:
        return date_str, None
    return date_str, t

# ============ ����� ������ ������� �� ��� ID ============
def get_client_appointments(uid):
    """������� ������ ������� �� ��� vk_id, ��������������� �� ���������."""
    now = datetime.now()
    result = []
    with LOCK:
        for row in read_appointments():
            if len(row) > 5 and row[5].strip() == str(uid):
                appt_dt = get_full_dt(row)
                if appt_dt and appt_dt >= now:
                    result.append(row)
    return sort_appointments(result)

# ============ ������� ���� ============
def main():
    global REMINDER_VK, last_appointments
    init_files()
    load_schedule()
    load_blocked_slots()
    cleanup_past_dates()
    cleanup_past_appointments()
    vk_session = vk_api.VkApi(token=TOKEN)
    vk = vk_session.get_api()
    REMINDER_VK = vk
    threading.Thread(target=reminders_loop, daemon=True).start()
    print("��� ������� (� �������������)...")

    for event in listen_events(vk_session):
        if event.type != VkEventType.MESSAGE_NEW or not event.to_me or not event.text:
            continue

        uid = event.user_id
        raw_text = event.text.strip()
        text = raw_text.lower()

        payload = {}
        if hasattr(event, 'payload') and event.payload:
            if isinstance(event.payload, dict):
                payload = event.payload
            else:
                try:
                    payload = json.loads(event.payload)
                except Exception:
                    pass

        # ================= ������ =================
        if uid in MASTER_IDS:
            if text == "������" and user_data.get(uid, {}).get('state') in (
                    STATE_M_BOOK_SERVICE, STATE_M_BOOK_DATE,
                    STATE_M_BOOK_TIME, STATE_M_BOOK_NAME, STATE_M_BOOK_PHONE,
                    STATE_MASTER_WAITING_BLOCK, STATE_MASTER_WAITING_UNBLOCK,
                    STATE_MASTER_WAITING_MOVE):
                user_data[uid] = {'state': STATE_START}
                send(vk, uid, "��������. ����������� � ����.", kb_master_main())
                continue

            if text in ("������", "����"):
                send(vk, uid, "������, ������! �������� ��������:", kb_master_main())
                continue

            if text.startswith("����� "):
                addr = raw_text[6:].strip()
                save_address(addr)
                send(vk, uid, f"����� ��������: {addr}")
                continue

            if text.startswith("���������"):
                arg = raw_text[len("���������"):].strip()
                if not last_appointments:
                    send(vk, uid, "������� �������� ������ ������� (���� ������), "
                                  "����� ��������: ��������� �����\n��������: ��������� 2")
                    continue
                if not arg.isdigit():
                    send(vk, uid, f"������� ����� ������ �� 1 �� {len(last_appointments)}.\n"
                                  "������: ���� ������.")
                    continue
                idx = int(arg)
                if not (1 <= idx <= len(last_appointments)):
                    send(vk, uid, f"������ � ������� {idx} ��� � ������� ������.\n"
                                  "�������� ����������: ���� ������.")
                    continue
                user_data[uid] = {'state': STATE_MASTER_WAITING_MOVE, 'move_idx': idx}
                row = last_appointments[idx - 1]
                send(vk, uid, f"��������� ������ �{idx}: {row[0]}, {row[2]} ({row[3]} {row[4]}).\n"
                              "�������� ����� ���� � �����: 05.12.2026 15:00 (��� 5.12 15)",
                     kb_cancel_only())
                continue

            m_state = user_data.get(uid, {}).get('state')

            if m_state == STATE_MASTER_WAITING_MOVE:
                date_str, time_str = parse_date_time(raw_text)
                if not date_str:
                    send(vk, uid, "�� ������ ����. ������: 05.12.2026 15:00", kb_cancel_only())
                    continue
                if not time_str:
                    send(vk, uid, "������� � �����. ������: 05.12.2026 15:00 (��� 5.12 15)", kb_cancel_only())
                    continue
                if date_str not in master_schedule:
                    send(vk, uid, f"���� {date_str} ��� � �������. �������� ������.", kb_cancel_only())
                    continue
                if time_str not in master_schedule[date_str]:
                    send(vk, uid, f"����� {time_str} �� {date_str} ��� � �������.\n"
                                  f"���������: {', '.join(master_schedule[date_str])}", kb_cancel_only())
                    continue
                if (date_str, time_str) in blocked_slots:
                    send(vk, uid, "���� ���� �����. ������� ������� ��� (�������� ����).", kb_cancel_only())
                    continue
                if time_str in get_busy_times(date_str):
                    send(vk, uid, f"�� {date_str} {time_str} ��� ���� ������ ������. �������� ������ �����.", kb_cancel_only())
                    continue
                idx = user_data[uid].get('move_idx')
                moved = move_appointment(idx, date_str, time_str)
                user_data[uid] = {'state': STATE_START}
                if not moved:
                    send(vk, uid, "�� ������� ��������� ������. �������� ���� ������ � ���������� �����.", kb_master_main())
                    continue
                send(vk, uid, f"���������! ������ ������:\n{moved[0]}, {moved[2]} � {date_str} � {time_str}\n"
                              "������� ���������� �����������, ����������� ����� �� ������ �������.",
                     kb_master_main())
                vk_id = moved[5].strip() if len(moved) > 5 else ''
                if vk_id.isdigit():
                    send(vk, int(vk_id),
                         f"{moved[0]}, ���� ������ ����������!\n"
                         f"������: {moved[2]}\n����� �����: {date_str} � {time_str}\n�����: {get_address()}",
                         kb_main())
                continue

            if text == "�������� �������" or text == "��������":
                services = get_services()
                if not services:
                    send(vk, uid, "������� �������� ������ (������� �������).")
                else:
                    user_data[uid] = {'state': STATE_M_BOOK_SERVICE}
                    send(vk, uid, "��������� �������. �������� ������:", kb_services(services))
                continue

            if m_state == STATE_M_BOOK_SERVICE:
                chosen_service = None
                if 'service' in payload:
                    chosen_service = payload['service']
                else:
                    for s in get_services():
                        if s['name'].lower() in text:
                            chosen_service = s['name']
                            break
                if chosen_service:
                    user_data[uid] = {'state': STATE_M_BOOK_DATE, 'service': chosen_service}
                    dates_msg = build_dates_message()
                    if dates_msg:
                        send(vk, uid, f"������: {chosen_service}.\n\n{dates_msg}", kb_cancel_only())
                    else:
                        user_data[uid] = {'state': STATE_START}
                        send(vk, uid, "��������� ��� ���. ������� ������.", kb_master_main())
                else:
                    send(vk, uid, "�������� ������ �� ������.", kb_services(get_services()))
                continue

            if m_state == STATE_M_BOOK_DATE:
                norm = normalize_date(raw_text)
                if not norm:
                    send(vk, uid, "�� ������ ����. ��������: 05.12.2026 ��� 5.12", kb_cancel_only())
                    continue
                if norm < datetime.now().strftime("%d.%m.%Y"):
                    send(vk, uid, f"���� {norm} ��� ������. �������� �������.", kb_cancel_only())
                    continue
                if norm not in master_schedule:
                    send(vk, uid, "����� ���� ��� � �������. �������� ������ ��� �������� � � ������.", kb_cancel_only())
                    continue
                free = get_free_times(norm)
                if not free:
                    send(vk, uid, f"�� {norm} �� ������. �������� ������ ����.", kb_cancel_only())
                    continue
                user_data[uid]['date'] = norm
                user_data[uid]['state'] = STATE_M_BOOK_TIME
                send(vk, uid, f"����: {norm}. �������� �����:", kb_times(norm))
                continue

            if m_state == STATE_M_BOOK_TIME:
                chosen_time = None
                if 'time' in payload:
                    chosen_time = payload['time']
                elif raw_text in master_schedule.get(user_data[uid].get('date'), []):
                    chosen_time = raw_text
                if chosen_time:
                    free = get_free_times(user_data[uid]['date'])
                    if chosen_time in free:
                        user_data[uid]['time'] = chosen_time
                        user_data[uid]['state'] = STATE_M_BOOK_NAME
                        send(vk, uid, f"�����: {chosen_time}.\n��� �������:")
                    else:
                        send(vk, uid, "��� ����� ��� ������. �������� ������:", kb_times(user_data[uid]['date']))
                else:
                    send(vk, uid, "�������� ����� �� ������.", kb_times(user_data[uid]['date']))
                continue

            if m_state == STATE_M_BOOK_NAME:
                user_data[uid]['name'] = raw_text
                user_data[uid]['state'] = STATE_M_BOOK_PHONE
                send(vk, uid, f"������� �������������, {raw_text}!\n������� �������:")
                continue

            if m_state == STATE_M_BOOK_PHONE:
                data = user_data[uid]
                data['phone'] = raw_text
                save_appointment(data)
                note = "" if str(data.get('vk_id', '')).strip().isdigit() else \
                    "\n��������: � ������� ��� ID �� � ����������� ��� ��������� �� ���������."
                send(vk, uid,
                     f"��������!\n������: {data['service']}\n����: {data['date']}\n"
                     f"�����: {data['time']}\n������: {data['name']} ({data['phone']}){note}",
                     kb_master_main())
                user_data[uid] = {'state': STATE_START}
                continue

            # ===== ������� �������� =====
            if text == "�������":
                if not pending_questions:
                    send(vk, uid, "����� �������� ���.", kb_master_main())
                else:
                    msg = "������� ��������:\n"
                    for i, q in enumerate(pending_questions, start=1):
                        link = vk_link(q['client'])
                        who = f"ID {q['client']}" + (f", {link}" if link else "")
                        msg += f"#{i}. {who}\n   {q['text'][:100]}\n"
                    msg += "\n��������: ����� ����� �����\n��������: ����� 1 ��, ��������� � 15:00"
                    send(vk, uid, msg, kb_master_main())
                continue

            if text == "�����" or text.startswith("����� "):
                arg = raw_text[len("�����"):].strip()
                if not pending_questions:
                    send(vk, uid, "����� �������� ���.", kb_master_main())
                    continue
                parts = arg.split()
                qnum = None
                reply_text = arg
                if parts and parts[0].isdigit() and 1 <= int(parts[0]) <= len(pending_questions):
                    qnum = int(parts[0])
                    reply_text = " ".join(parts[1:])
                elif len(pending_questions) == 1:
                    qnum = 1
                if not qnum:
                    send(vk, uid, f"������� ����� ������� �� 1 �� {len(pending_questions)}.\n������: ���������.", kb_master_main())
                    continue
                if not reply_text:
                    send(vk, uid, "�������� ����� ������.\n��������: ����� 1 ��, ��������� � 15:00", kb_master_main())
                    continue
                q = pending_questions.pop(qnum - 1)
                cid = q['client']
                send(vk, cid, f"����� ������� �� ������ �������:\n{reply_text}", kb_main())
                send(vk, uid, f"����� ��������� ������� ID {cid}. �������� ��������: {len(pending_questions)}.", kb_master_main())
                continue

            if text == "������ ����":
                user_data[uid] = {'state': STATE_MASTER_WAITING_BLOCK}
                send(vk, uid, "�������� ���� � ����� �����.\n��������: 05.12.2026 14:00 (��� 5.12 14)",
                     kb_cancel_only())
                continue

            if m_state == STATE_MASTER_WAITING_BLOCK:
                date_str, time_str = parse_date_time(raw_text)
                if not date_str:
                    send(vk, uid, "�� ������ ����. ��������: 05.12.2026 14:00", kb_cancel_only())
                    continue
                if not time_str:
                    send(vk, uid, "�� ������ �����. ������� � ����, � �����: 05.12.2026 14:00", kb_cancel_only())
                    continue
                if date_str not in master_schedule:
                    send(vk, uid, f"���� {date_str} ��� � �������.", kb_master_main())
                    user_data[uid] = {'state': STATE_START}
                    continue
                if time_str not in master_schedule[date_str]:
                    send(vk, uid, f"����� {time_str} �� {date_str} ��� � �������.\n"
                                  f"��������� �����: {', '.join(master_schedule[date_str])}", kb_master_main())
                    user_data[uid] = {'state': STATE_START}
                    continue
                if (date_str, time_str) in blocked_slots:
                    send(vk, uid, f"���� {date_str} {time_str} ��� �����.", kb_master_main())
                    user_data[uid] = {'state': STATE_START}
                    continue
                if time_str in get_busy_times(date_str):
                    send(vk, uid, f"�� {date_str} {time_str} ��� ���� ������ �������!\n"
                                  f"������� ������� ������ � ���� ������, ����� ��������� ����.",
                         kb_master_main())
                    user_data[uid] = {'state': STATE_START}
                    continue
                block_slot(date_str, time_str)
                send(vk, uid, f"���� {date_str} {time_str} ����� � ������� �� ���� ���������� �� ������.",
                     kb_master_main())
                user_data[uid] = {'state': STATE_START}
                continue

            if text == "������� ����":
                user_data[uid] = {'state': STATE_MASTER_WAITING_UNBLOCK}
                if not blocked_slots:
                    send(vk, uid, "������� ������ ���� ���.", kb_master_main())
                    user_data[uid] = {'state': STATE_START}
                else:
                    send(vk, uid, "�������� ���� � ����� �����.\n��������: 05.12.2026 14:00", kb_cancel_only())
                continue

            if m_state == STATE_MASTER_WAITING_UNBLOCK:
                date_str, time_str = parse_date_time(raw_text)
                if not date_str or not time_str:
                    send(vk, uid, "�� ������. ������: 05.12.2026 14:00", kb_cancel_only())
                    continue
                if unblock_slot(date_str, time_str):
                    send(vk, uid, f"���� {date_str} {time_str} ����� �������� ��� ������.", kb_master_main())
                else:
                    send(vk, uid, f"���� {date_str} {time_str} �� ������ ����� �������.\n{get_blocked_list() or '������� ������ ���.'}",
                         kb_master_main())
                user_data[uid] = {'state': STATE_START}
                continue

            if text == "������� �����":
                bl = get_blocked_list()
                send(vk, uid, bl if bl else "������� ������ ���.", kb_master_main())
                continue

            if text == "��� ������":
                with LOCK:
                    rows = read_appointments()
                if not rows:
                    last_appointments = []
                    send(vk, uid, "������� ���� ���.")
                else:
                    rows = sort_appointments(rows)
                    last_appointments = rows
                    msg = "������ (�� ���������):\n"
                    for i, r in enumerate(rows, start=1):
                        if r[6] == '��':
                            status = "? ������������"
                        elif r[7] == '��':
                            status = "? ����������� ����������, ��� ������"
                        else:
                            status = "�"
                        msg += f"{i}. {r[3]} {r[4]} � {r[0]} ({r[1]}), {r[2]}  [{status}]\n"
                        link = vk_link(r[5]) if len(r) >= 6 else None
                        if link:
                            msg += f"   �������� �������: {link}\n"
                        else:
                            msg += "   �������� �������: ��� (�������� �������)\n"
                    msg += ("\n�������: ������� �����\n���������: ��������� �����\n"
                            "��������: ��������� 2")
                    send(vk, uid, msg)
                continue

            if text == "������":
                services = get_services()
                if services:
                    msg = "���� ������:\n" + "\n".join(
                        f"- {s['name']} � {s['price']}�" for s in services)
                else:
                    msg = "����� ���� ���. �������� ������: �������� ����� 1000"
                msg += "\n\n�������:\n�������� ������ ����\n������� ������\n(��������: �������� ��������� ������ 1000)"
                send(vk, uid, msg)
                continue

            if text.startswith("�������� "):
                arg = raw_text[len("�������� "):].strip()
                parts = arg.split()
                if len(parts) >= 2:
                    last = parts[-1]
                    if last.isdigit() or (last[:-1].isdigit() and last.endswith(('�', '�'))):
                        price = last.rstrip('��')
                        name = " ".join(parts[:-1])
                    else:
                        send(vk, uid, "�� ������ ����. ������: �������� �������� ����\n"
                                      "��������: �������� ��������� ������ 1000")
                        continue
                    if name:
                        add_service(name, price)
                        send(vk, uid, f"������ �{name}� ���������, ���� {price}�.")
                    else:
                        send(vk, uid, "����� � ��������, � ����.\n��������: �������� ��������� ������ 1000")
                else:
                    send(vk, uid, "������: �������� �������� ����\n��������: �������� ��������� ������ 1000")
                continue

            if text.startswith("������� "):
                arg = raw_text[len("������� "):].strip()
                parts = arg.split()
                if len(parts) == 1 and parts[0].isdigit():
                    idx = int(parts[0])
                    row = delete_appointment_by_index(idx)
                    if row:
                        send(vk, uid,
                             f"������ �������: {row[3]} {row[4]} � {row[0]}.\n"
                             f"���� �� ��� ���� ����� ��������.")
                        vk_id = row[5].strip() if len(row) > 5 else ''
                        if vk_id.isdigit():
                            send(vk, int(vk_id),
                                 f"{row[0]}, � ���������, ���� ������ �� {row[3]} {row[4]} �������� ��������.\n"
                                 "���� ����� �� ��������, ���������� ������: �������� ������������.",
                                 kb_main())
                    else:
                        send(vk, uid,
                             f"������ � ������� {idx} ���.\n"
                             f"���������� ���������� ������: ������� ���� ������.")
                    continue
                if parts:
                    last = parts[-1]
                    if last.isdigit() or (last[:-1].isdigit() and last.endswith(('�', '�'))):
                        parts = parts[:-1]
                name = " ".join(parts)
                if name and delete_service(name):
                    send(vk, uid, f"������ �{name}� �������.")
                else:
                    send(vk, uid, f"������ �{name}� �� �������. ���������� ������ ��������: �������.")
                continue

            if text == "������ ������":
                user_data[uid] = {'state': STATE_MASTER_WAITING_HOURS}
                send(vk, uid,
                     "�������� ���� � ����� ����� �������.\n"
                     "��������: ���� ������ ����� (����� ������ 2 ����).\n"
                     "���� ����: ���� ���.\n\n"
                     "������: 1.12.2026 10 20, 2.12.2026 10 18, 3.12.2026 16\n\n"
                     "���� ���� ��� ���� � �������, �� ����� ����� �������� ������.")
                continue

            if user_data.get(uid, {}).get('state') == STATE_MASTER_WAITING_HOURS:
                parsed = parse_schedule_input(raw_text)
                if parsed:
                    for date_str, slots in parsed.items():
                        master_schedule[date_str] = sorted(set(slots))
                    save_schedule_to_file()
                    preview = "\n".join(f"{d}: {', '.join(master_schedule[d])}" for d in parsed)
                    send(vk, uid, f"������ ��������.\n\n{preview}", kb_master_main())
                else:
                    send(vk, uid, "������. ��������� ������:\n1.12.2026 10 20, 2.12.2026 10 18, 3.12.2026 16")
                user_data[uid] = {'state': STATE_START}
                continue

            if text == "������":
                send(vk, uid, get_schedule_list(), kb_master_main())
                continue

            if text == "�������� ������":
                clear_schedule()
                send(vk, uid, "������ ��������� ������.", kb_master_main())
                continue

            if text == "��������":
                user_data[uid] = {'state': STATE_MASTER_WAITING_DAYOFF}
                send(vk, uid, "�������� ���� ��������� (��������: 25.12.2026).", kb_master_main())
                continue

            if user_data.get(uid, {}).get('state') == STATE_MASTER_WAITING_DAYOFF:
                date_str = normalize_date(raw_text)
                if date_str and add_day_off(date_str):
                    send(vk, uid, f"{date_str} ������ ��������.", kb_master_main())
                else:
                    send(vk, uid, f"���� {raw_text} �� ������� � �������.", kb_master_main())
                user_data[uid] = {'state': STATE_START}
                continue
            continue

        # ================= ������� =================
        if text == "������":
            user_data[uid] = {'state': STATE_START}
            send(vk, uid, "������, ��������. �������� ������������, ����� ������ ������.", kb_main())
            continue

        # --- ������������� ������ �� ����������� ---
        if text in ("+", "�����������", "�����", "����"):
            my_appts = get_client_appointments(uid)
            target = None
            for row in my_appts:
                if row[6] != '��':
                    target = row
                    break
            if target:
                with LOCK:
                    rows = read_appointments()
                    for r in rows:
                        if r[3] == target[3] and r[4] == target[4] and r[5].strip() == str(uid):
                            r[6] = '��'
                            rewrite_appointments(rows)
                            break
                send(vk, uid, f"�������, ��� ��� {target[3]} � {target[4]}! ??", kb_main())
                for mid in MASTER_IDS:
                    send(vk, mid, f"? ������ {target[0]} ���������� ������ {target[3]} {target[4]} ({target[2]}).")
            else:
                send(vk, uid, "������������ ������ ������ � �������� ������� �� �����.", kb_main())
            continue

        if text in ("�� �����", "�������� ������"):
            my_appts = get_client_appointments(uid)
            if not my_appts:
                send(vk, uid, "� ��� ��� ������� �������, �������� ������.", kb_main())
                continue
            if len(my_appts) == 1:
                user_data[uid] = {'state': STATE_CLIENT_CANCEL_CONFIRM, 'cancel_row': my_appts[0]}
                r = my_appts[0]
                send(vk, uid, f"���� ������: {r[2]} � {r[3]} � {r[4]}.\n"
                              "����� ��������? �������� ��� ��� ����.", kb_cancel_only())
            else:
                user_data[uid] = {'state': STATE_CLIENT_CANCEL_CHOICE,
                                  'cancel_list': my_appts}
                msg = "� ��� ��������� �������. ����� ��������?\n"
                for i, r in enumerate(my_appts, start=1):
                    msg += f"{i}. {r[2]} � {r[3]} � {r[4]}\n"
                msg += "\n�������� �����."
                send(vk, uid, msg, kb_cancel_only())
            continue

        state = user_data.get(uid, {}).get('state')

        if state == STATE_CLIENT_CANCEL_CHOICE:
            if raw_text.isdigit():
                lst = user_data[uid].get('cancel_list', [])
                idx = int(raw_text)
                if 1 <= idx <= len(lst):
                    user_data[uid]['cancel_row'] = lst[idx - 1]
                    user_data[uid]['state'] = STATE_CLIENT_CANCEL_CONFIRM
                    r = lst[idx - 1]
                    send(vk, uid, f"�������� {r[2]} � {r[3]} � {r[4]}? �������� ��� ��� ����.", kb_cancel_only())
                else:
                    send(vk, uid, f"�������� ����� �� 1 �� {len(lst)}.")
            else:
                send(vk, uid, "�������� ����� ������ ������� ��� �������.")
            continue

        if state == STATE_CLIENT_CANCEL_CONFIRM:
            if text == "��":
                r = user_data[uid].get('cancel_row')
                user_data[uid] = {'state': STATE_START}
                if r and cancel_appointment(r[3], r[4]):
                    send(vk, uid, "������ ��������. ����� ����� ��� � ������ ���! �������� ������������, ����� ���������.", kb_main())
                    for mid in MASTER_IDS:
                        link = vk_link(uid)
                        extra = f"\n��������: {link}" if link else ""
                        send(vk, mid, f"? ������ ��� ������� ������:\n{r[0]} ({r[1]})\n"
                                      f"{r[2]} � {r[3]} � {r[4]}.{extra}\n���� ����� ��������.")
                else:
                    send(vk, uid, "�� ����� ��� ������ � ��������, � ��� ��������.", kb_main())
            elif text in ("���", "������"):
                user_data[uid] = {'state': STATE_START}
                send(vk, uid, "������, ������ ������� � ����. �� �������!", kb_main())
            else:
                send(vk, uid, "�������� ���, ����� ��������, ��� ����, ����� ��������.")
            continue

        if uid not in user_data:
            user_data[uid] = {'state': STATE_START}
        state = user_data[uid]['state']

        if text in ("������", "����", "������"):
            user_data[uid]['state'] = STATE_START
            send(vk, uid, "������������! � ��� ��� ������.", kb_main())
            continue

        if text == "�����":
            services = get_services()
            if not services:
                send(vk, uid, "������ ���� �� ������� ������.", kb_main())
            else:
                send(vk, uid, "�����:\n" + "\n".join(
                    [f"- {s['name']} - {s['price']}�" for s in services]), kb_main())
            continue

        if text == "�����":
            send(vk, uid, f"���� ��� �� ������: {get_address()}", kb_main())
            continue

        if text == "������ �������":
            user_data[uid]['state'] = STATE_IN_DIALOG
            send(vk, uid, "�������� ��� ������:")
            continue

        if state == STATE_IN_DIALOG:
            pending_questions.append({'client': uid, 'text': raw_text})
            qnum = len(pending_questions)
            link = vk_link(uid)
            extra = f"\n�������� �������: {link}" if link else ""
            for mid in MASTER_IDS:
                send(vk, mid, f"����� ������ #{qnum} �� ������� (ID: {uid}).{extra}\n"
                              f"����� ��������, ��������: ����� {qnum} � ����� ������",
                     forward_messages=event.message_id)
            send(vk, uid, "�������� ������ �������. ����� ����� ���� ��. ����� ������.", kb_main())
            user_data[uid]['state'] = STATE_START
            continue

        if state == STATE_START:
            if "����������" in text:
                services = get_services()
                if not services:
                    send(vk, uid, "������ ���� �� ������� ������.")
                else:
                    user_data[uid]['state'] = STATE_AWAITING_SERVICE
                    send(vk, uid, "�������� ������:", kb_services(services))

        elif state == STATE_AWAITING_SERVICE:
            chosen_service = None
            if 'service' in payload:
                chosen_service = payload['service']
            else:
                services = get_services()
                for s in services:
                    if s['name'].lower() in text:
                        chosen_service = s['name']
                        break
            if chosen_service:
                user_data[uid]['service'] = chosen_service
                dates_msg = build_dates_message()
                if dates_msg:
                    user_data[uid]['state'] = STATE_AWAITING_DATE
                    send(vk, uid, f"�������: {chosen_service}.\n\n{dates_msg}", kb_cancel_only())
                else:
                    user_data[uid]['state'] = STATE_START
                    send(vk, uid, "��������� ��� ���� ���. ���������� �����.", kb_main())
            else:
                send(vk, uid, "����������, �������� ������ �� ������.", kb_services(get_services()))

        elif state == STATE_AWAITING_DATE:
            norm = normalize_date(raw_text)

            if not norm:
                dates_msg = build_dates_message()
                msg = "�� ������ ����. �������� � �������, �������� 05.12.2026."
                if dates_msg:
                    send(vk, uid, msg + "\n\n" + dates_msg, kb_cancel_only())
                else:
                    user_data[uid]['state'] = STATE_START
                    send(vk, uid, "��������� ��� ���� ���.", kb_main())
                continue

            if norm < datetime.now().strftime("%d.%m.%Y"):
                dates_msg = build_dates_message()
                msg = f"���� {norm} ��� ������. �������� ������� ���� �� ������:"
                if dates_msg:
                    send(vk, uid, msg + "\n\n" + dates_msg, kb_cancel_only())
                else:
                    user_data[uid]['state'] = STATE_START
                    send(vk, uid, "��������� ��� � ������� ���� ���.", kb_main())
                continue

            if norm not in master_schedule:
                dates_msg = build_dates_message()
                msg = "����� ���� ��� � ������� �������. �������� �� ������:"
                if dates_msg:
                    send(vk, uid, msg + "\n\n" + dates_msg, kb_cancel_only())
                else:
                    user_data[uid]['state'] = STATE_START
                    send(vk, uid, "��������� ��� � ������� ���� ���.", kb_main())
                continue

            free = get_free_times(norm)
            if not free:
                dates_msg = build_dates_message()
                msg = f"�� {norm} �� ������. �������� ������ ����:"
                if dates_msg:
                    send(vk, uid, msg + "\n\n" + dates_msg, kb_cancel_only())
                else:
                    user_data[uid]['state'] = STATE_START
                    send(vk, uid, "��������� ��� � ������� ���� ���.", kb_main())
                continue

            user_data[uid]['date'] = norm
            user_data[uid]['state'] = STATE_AWAITING_TIME
            send(vk, uid, f"����: {norm}. �������� �����:", kb_times(norm))

        elif state == STATE_AWAITING_TIME:
            chosen_time = None
            if 'time' in payload:
                chosen_time = payload['time']
            elif raw_text in master_schedule.get(user_data[uid].get('date'), []):
                chosen_time = raw_text
            if chosen_time:
                free = get_free_times(user_data[uid]['date'])
                if chosen_time in free:
                    user_data[uid]['time'] = chosen_time
                    user_data[uid]['state'] = STATE_AWAITING_NAME
                    send(vk, uid, f"������� {chosen_time}.\n���� ���:")
                else:
                    send(vk, uid, "��� ����� ��� ������. �������� ������:", kb_times(user_data[uid]['date']))
            else:
                send(vk, uid, "�������� ����� �� ������.", kb_times(user_data[uid]['date']))

        elif state == STATE_AWAITING_NAME:
            user_data[uid]['name'] = raw_text
            user_data[uid]['state'] = STATE_AWAITING_PHONE
            send(vk, uid, f"������� �������������, {raw_text}!\n��� �������:")

        elif state == STATE_AWAITING_PHONE:
            user_data[uid]['phone'] = raw_text
            user_data[uid]['vk_id'] = uid
            data = user_data[uid]
            save_appointment(data)
            addr = get_address()
            send(vk, uid,
                 f"�������! �� ��������:\n������: {data['service']}\n����: {data['date']}\n"
                 f"�����: {data['time']}\n\n�����: {addr}\n\n"
                 f"�� ����� �� ������ ������ ����������� � ������ �������� �+�, ����� �����������.",
                 kb_main())
            link = vk_link(uid)
            for mid in MASTER_IDS:
                msg = f"����� ������!\n{data['name']} ({data['phone']})\n" \
                      f"{data['service']} - {data['date']} � {data['time']}"
                if link:
                    msg += f"\n��������: {link}"
                send(vk, mid, msg)
            user_data[uid]['state'] = STATE_START

if __name__ == "__main__":
    main()

