import socket
import threading
import json
import struct
import sqlite3
import hashlib

IP = '0.0.0.0'
PORT = 9999
DB_PATH = 'chat.db'

clients = {}
lock = threading.Lock()


class Database:
    def __init__(self):
        self.conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        self.cursor = self.conn.cursor()
        self.create_tables()

    def create_tables(self):
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password TEXT NOT NULL
            )
        ''')
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender TEXT,
                receiver TEXT,
                content TEXT,
                msg_type TEXT,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        self.conn.commit()

    def register_user(self, username, password):
        pwd_hash = hashlib.sha256(password.encode()).hexdigest()
        try:
            self.cursor.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, pwd_hash))
            self.conn.commit()
            return True, "注册成功"
        except sqlite3.IntegrityError:
            return False, "用户名已存在"
        except Exception as e:
            return False, f"注册错误: {e}"

    def verify_login(self, username, password):
        pwd_hash = hashlib.sha256(password.encode()).hexdigest()
        self.cursor.execute("SELECT * FROM users WHERE username=? AND password=?", (username, pwd_hash))
        return self.cursor.fetchone() is not None

    def save_message(self, sender, receiver, content, msg_type='text'):
        try:
            self.cursor.execute(
                "INSERT INTO history (sender, receiver, content, msg_type) VALUES (?, ?, ?, ?)",
                (sender, receiver, content, msg_type))
            self.conn.commit()
        except Exception as e:
            print(f"保存消息失败: {e}")


db = Database()


def send_json(sock, data):
    """发送带长度头的 JSON 消息"""
    try:
        json_bytes = json.dumps(data).encode('utf-8')
        header = struct.pack('>I', len(json_bytes))
        sock.sendall(header + json_bytes)
    except:
        pass


def recv_json(sock):
    """接收带长度头的 JSON 消息"""
    try:
        header = sock.recv(4)
        if not header:
            return None
        data_len = struct.unpack('>I', header)[0]

        recv_size = 0
        data_bytes = b''
        while recv_size < data_len:
            chunk = sock.recv(min(data_len - recv_size, 4096))
            if not chunk:
                break
            data_bytes += chunk
            recv_size += len(chunk)

        return json.loads(data_bytes.decode('utf-8'))
    except:
        return None


def broadcast(message_dict, exclude_user=None):
    """广播消息给所有在线用户"""
    with lock:
        if message_dict['type'] == 'user_list':
            message_dict['data'] = list(clients.keys())

        offline_users = []
        for user, sock in clients.items():
            if user == exclude_user:
                continue
            try:
                send_json(sock, message_dict)
            except:
                offline_users.append(user)

        for user in offline_users:
            del clients[user]


def handle_client(conn, addr):
    """处理单个客户端连接"""
    print(f"新连接: {addr}")
    user_name = None

    try:
        # 认证阶段
        authenticated = False
        while not authenticated:
            req = recv_json(conn)
            if not req:
                return

            action = req.get('type')
            u = req.get('username')
            p = req.get('password')

            if action == 'register':
                success, msg = db.register_user(u, p)
                send_json(conn, {
                    'type': 'auth_response',
                    'status': 'success' if success else 'fail',
                    'message': msg
                })

            elif action == 'login':
                if db.verify_login(u, p):
                    with lock:
                        if u in clients:
                            send_json(conn, {
                                'type': 'auth_response',
                                'status': 'fail',
                                'message': '用户已在线'
                            })
                            continue
                        clients[u] = conn
                        user_name = u

                    authenticated = True
                    send_json(conn, {
                        'type': 'auth_response',
                        'status': 'success',
                        'message': '登录成功'
                    })
                else:
                    send_json(conn, {
                        'type': 'auth_response',
                        'status': 'fail',
                        'message': '用户名或密码错误'
                    })

        # 聊天阶段
        print(f"{user_name} 登录成功")
        send_json(conn, {'type': 'system', 'data': f'欢迎 {user_name} 进入聊天室'})
        broadcast({'type': 'user_list', 'data': []})
        broadcast(
            {'type': 'message', 'from': 'System', 'data': f'{user_name} 上线了', 'is_image': False},
            exclude_user=user_name
        )

        while True:
            msg = recv_json(conn)
            if not msg:
                break

            msg_type = msg.get('type')
            content = msg.get('data')
            is_image = msg.get('is_image', False)
            msg_db_type = 'image' if is_image else 'text'
            msg['from'] = user_name

            if msg_type == 'broadcast':
                db.save_message(user_name, 'ALL', content, msg_db_type)
                broadcast({'type': 'message', 'from': user_name, 'data': content, 'is_image': is_image})

            elif msg_type == 'private':
                target = msg.get('to')
                db.save_message(user_name, target, content, msg_db_type)
                with lock:
                    if target in clients:
                        send_json(clients[target], {
                            'type': 'private',
                            'from': user_name,
                            'data': content,
                            'is_image': is_image
                        })
                    else:
                        send_json(conn, {'type': 'system', 'data': f'用户 {target} 不在线'})

    except Exception as e:
        print(f"异常: {e}")

    finally:
        if user_name:
            with lock:
                if user_name in clients:
                    del clients[user_name]
            broadcast({'type': 'user_list', 'data': []})
            broadcast({'type': 'message', 'from': 'System', 'data': f'{user_name} 下线了', 'is_image': False})
        conn.close()


def start_server():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind((IP, PORT))
    server.listen(10)
    print(f"服务器启动，监听 {IP}:{PORT}")

    while True:
        conn, addr = server.accept()
        t = threading.Thread(target=handle_client, args=(conn, addr))
        t.setDaemon(True)
        t.start()


if __name__ == '__main__':
    start_server()
