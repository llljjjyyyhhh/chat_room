# ============================================================
# server.py - 聊天室服务端
# 功能：接受多个客户端连接，处理注册/登录/群聊/私聊/图片转发
# ============================================================

# --- 导入模块 ---
import socket       # Python 内置的网络通信模块，用来创建 TCP 连接
import threading    # 多线程模块，让服务器能同时处理多个客户端
import json         # JSON 序列化/反序列化，用来把 Python 字典转成字符串传输
import struct       # 处理二进制数据的模块，这里用来打包/解包消息长度（4字节整数）
import sqlite3      # Python 内置的轻量级数据库，数据存在本地文件里
import hashlib      # 哈希算法模块，用来对密码做 SHA-256 加密
import time         # 时间模块（当前代码未实际使用，可忽略）

# --- 服务器配置 ---
IP = '0.0.0.0'    # 监听的 IP 地址，127.0.0.1 表示只接受本机连接；改成 '0.0.0.0' 可接受局域网连接
PORT = 9999          # 监听的端口号，客户端连接时要用同一个端口
DB_PATH = 'chat.db'  # SQLite 数据库文件路径，会自动创建

# --- 全局变量 ---
# clients 字典：存储当前所有在线用户，格式为 {用户名: socket连接对象}
# 比如 {"张三": <socket对象>, "李四": <socket对象>}
# 通过这个字典，服务器知道谁在线，也能找到对应的 socket 给他发消息
clients = {}

# 线程锁：因为多个线程会同时读写 clients 字典，不加锁会导致数据混乱
# 比如线程A在遍历字典，线程B同时删除了一个元素，就会报错
lock = threading.Lock()


# ============================================================
# 数据库类：封装所有数据库操作
# ============================================================
class Database:
    def __init__(self):
        # 连接数据库（如果 chat.db 文件不存在会自动创建）
        # check_same_thread=False：允许多个线程共用同一个数据库连接
        # 注意：这只适合 Demo，正式项目应该用"连接池"（每个线程一个连接）
        self.conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        # cursor 是"游标"，通过它来执行 SQL 语句
        self.cursor = self.conn.cursor()
        # 初始化时自动建表
        self.create_tables()

    def create_tables(self):
        """创建数据库表（如果不存在的话）"""

        # 用户表 users：
        #   username - 用户名，TEXT 类型，PRIMARY KEY 表示主键（不能重复）
        #   password - 密码的哈希值，TEXT 类型，NOT NULL 表示不能为空
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password TEXT NOT NULL
            )
        ''')

        # 聊天记录表 history：
        #   id        - 自增主键，每条记录自动编号
        #   sender    - 发送者用户名
        #   receiver  - 接收者用户名（群聊时为 'ALL'）
        #   content   - 消息内容（文字或图片的 base64 编码）
        #   msg_type  - 消息类型：'text' 或 'image'
        #   timestamp - 时间戳，DEFAULT CURRENT_TIMESTAMP 表示自动填入当前时间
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
        # commit() 提交事务，让建表操作生效
        self.conn.commit()

    def register_user(self, username, password):
        """
        注册新用户
        参数：username - 用户名, password - 明文密码
        返回：(是否成功, 提示消息) 的元组
        """
        # 密码安全处理：不存明文密码，而是存 SHA-256 哈希值
        # 比如密码 "123456" 会变成 "8d969eef6ecad3c29a3a629280e686cf..."
        # 这样即使数据库泄露，攻击者也看不到原始密码
        pwd_hash = hashlib.sha256(password.encode()).hexdigest()
        try:
            # 用 ? 占位符防止 SQL 注入攻击（不要用字符串拼接！）
            self.cursor.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, pwd_hash))
            self.conn.commit()
            return True, "注册成功"
        except sqlite3.IntegrityError:
            # 主键冲突 = 用户名已存在
            return False, "用户名已存在"
        except Exception as e:
            return False, f"注册错误: {e}"

    def verify_login(self, username, password):
        """
        验证登录：把用户输入的密码做同样的哈希，和数据库里存的比对
        返回：True（验证通过）或 False（用户名或密码错误）
        """
        pwd_hash = hashlib.sha256(password.encode()).hexdigest()
        self.cursor.execute("SELECT * FROM users WHERE username=? AND password=?", (username, pwd_hash))
        # fetchone() 取一条结果，如果没查到返回 None
        return self.cursor.fetchone() is not None

    def save_message(self, sender, receiver, content, msg_type='text'):
        """保存一条聊天记录到数据库"""
        try:
            self.cursor.execute("INSERT INTO history (sender, receiver, content, msg_type) VALUES (?, ?, ?, ?)",
                                (sender, receiver, content, msg_type))
            self.conn.commit()
        except Exception as e:
            print(f"保存消息失败: {e}")


# 程序启动时就创建数据库实例（全局唯一）
db = Database()


# ============================================================
# 网络通信：发送和接收 JSON 数据
# ============================================================
# 【重点】为什么需要这两个函数？—— 解决 TCP "粘包" 问题
#
# TCP 是"流式协议"，数据像水流一样连续传输，没有消息边界。
# 比如你连续发两条消息 "hello" 和 "world"，接收方可能一次收到 "helloworld"，
# 也可能收到 "hel" 和 "loworld"，这就是粘包/拆包问题。
#
# 解决方案：在每条消息前面加一个 4 字节的"长度头"，告诉接收方这条消息有多长。
# 格式：[4字节长度][JSON数据]
# 接收方先读 4 字节知道长度，再精确读取对应字节数的数据。

def send_json(sock, data):
    """
    发送一个 Python 字典（会自动转成 JSON）
    sock: socket 连接对象
    data: 要发送的字典，比如 {'type': 'message', 'data': 'hello'}
    """
    try:
        # 第1步：把字典转成 JSON 字符串，再编码成 bytes（网络传输必须是字节）
        json_str = json.dumps(data)           # dict → str，如 '{"type":"message"}'
        json_bytes = json_str.encode('utf-8') # str → bytes

        # 第2步：用 struct 打包数据长度为 4 字节大端序无符号整数
        # '>I' 的含义：'>' = 大端序（高位在前），'I' = unsigned int（4字节）
        # 比如长度是 100，打包后就是 b'\x00\x00\x00\x64'
        header = struct.pack('>I', len(json_bytes))

        # 第3步：先发长度头，再发数据体（sendall 保证全部发完）
        sock.sendall(header + json_bytes)
    except:
        pass  # 发送失败就忽略（对方可能已断开）


def recv_json(sock):
    """
    接收一条完整的 JSON 消息
    返回：解析后的 Python 字典，失败返回 None
    """
    try:
        # 第1步：先读 4 字节的长度头
        header = sock.recv(4)
        if not header: return None  # 对方关闭了连接

        # 第2步：解包得到数据长度（整数）
        data_len = struct.unpack('>I', header)[0]  # [0] 因为 unpack 返回元组

        # 第3步：循环读取，直到收满 data_len 个字节
        # 为什么要循环？因为一次 recv 不一定能收到全部数据（尤其是大数据如图片）
        recv_size = 0       # 已接收的字节数
        data_bytes = b''    # 累积接收的数据
        while recv_size < data_len:
            # 每次最多读 4096 字节，或者剩余未读的字节数（取较小值）
            chunk = sock.recv(min(data_len - recv_size, 4096))
            if not chunk: break       # 连接断开
            data_bytes += chunk       # 拼接数据
            recv_size += len(chunk)   # 更新已接收大小

        # 第4步：bytes → str → dict
        return json.loads(data_bytes.decode('utf-8'))
    except:
        return None


# ============================================================
# 广播函数：把消息发给所有在线用户
# ============================================================
def broadcast(message_dict, exclude_user=None):
    """
    广播消息给所有在线用户
    message_dict: 要广播的消息字典
    exclude_user: 排除某个用户不发（比如上线通知不需要发给自己）
    """
    # with lock 相当于"加锁"，保证同一时刻只有一个线程在操作 clients
    with lock:
        # 如果是用户列表类型的消息，自动填充当前在线用户名单
        if message_dict['type'] == 'user_list':
            message_dict['data'] = list(clients.keys())

        # 记录发送失败的用户（说明已掉线）
        offline_users = []
        for user, sock in clients.items():
            if user == exclude_user: continue  # 跳过被排除的用户
            try:
                send_json(sock, message_dict)
            except:
                offline_users.append(user)  # 发送失败，标记为离线

        # 清理已掉线的用户
        for user in offline_users:
            del clients[user]


# ============================================================
# 客户端处理函数：每个客户端连接都会在独立线程中运行这个函数
# ============================================================
def handle_client(conn, addr):
    """
    处理单个客户端的完整生命周期：认证 → 聊天 → 断开
    conn: 与客户端的 socket 连接
    addr: 客户端的地址 (IP, 端口)
    """
    print(f"新连接: {addr}")
    user_name = None  # 记录当前连接的用户名（认证成功后才有值）

    try:
        # ========== 阶段1：认证循环 ==========
        # 客户端必须先登录或注册，认证通过后才能进入聊天
        authenticated = False
        while not authenticated:
            # 等待客户端发来请求（登录或注册）
            req = recv_json(conn)
            if not req: return  # 客户端断开了，直接退出

            action = req.get('type')      # 'login' 或 'register'
            u = req.get('username')       # 用户名
            p = req.get('password')       # 密码

            if action == 'register':
                # --- 注册逻辑 ---
                success, msg = db.register_user(u, p)
                # 返回注册结果给客户端
                send_json(conn, {
                    'type': 'auth_response',
                    'status': 'success' if success else 'fail',
                    'message': msg
                })
                # 注册成功后不会自动登录，客户端需要再发一次 login 请求

            elif action == 'login':
                # --- 登录逻辑 ---
                if db.verify_login(u, p):
                    # 密码验证通过，但还要检查是否重复登录
                    with lock:
                        if u in clients:
                            # 该用户已经在线了（比如在另一台电脑登录了）
                            send_json(conn, {
                                'type': 'auth_response',
                                'status': 'fail',
                                'message': '用户已在线'
                            })
                            continue  # 回到 while 循环，等待重新输入

                        # 登录成功！把用户加入在线列表
                        clients[u] = conn
                        user_name = u

                    authenticated = True  # 跳出认证循环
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

        # ========== 阶段2：聊天循环 ==========
        print(f"{user_name} 登录成功")

        # 给当前用户发送欢迎消息
        send_json(conn, {'type': 'system', 'data': f'欢迎 {user_name} 进入聊天室'})
        # 广播更新在线用户列表（所有人都会收到最新的用户名单）
        broadcast({'type': 'user_list', 'data': []})
        # 广播上线通知（除了自己以外的人都会看到 "xxx 上线了"）
        broadcast(
            {'type': 'message', 'from': 'System', 'data': f'{user_name} 上线了', 'is_image': False},
            exclude_user=user_name
        )

        # 进入消息接收的无限循环
        while True:
            msg = recv_json(conn)
            if not msg: break  # 客户端断开连接，跳出循环

            msg_type = msg.get('type')              # 'broadcast'（群聊）或 'private'（私聊）
            content = msg.get('data')               # 消息内容
            is_image = msg.get('is_image', False)   # 是否是图片
            msg_db_type = 'image' if is_image else 'text'  # 数据库里存的类型标记

            # 服务端补充发送者信息（防止客户端伪造）
            msg['from'] = user_name

            if msg_type == 'broadcast':
                # --- 群聊：转发给所有人 ---
                db.save_message(user_name, 'ALL', content, msg_db_type)
                broadcast({'type': 'message', 'from': user_name, 'data': content, 'is_image': is_image})

            elif msg_type == 'private':
                # --- 私聊：只发给指定用户 ---
                target = msg.get('to')  # 目标用户名
                db.save_message(user_name, target, content, msg_db_type)

                with lock:
                    if target in clients:
                        # 目标在线，直接发送
                        send_json(clients[target], {
                            'type': 'private',
                            'from': user_name,
                            'data': content,
                            'is_image': is_image
                        })
                    else:
                        # 目标不在线，通知发送者
                        send_json(conn, {'type': 'system', 'data': f'用户 {target} 不在线'})

    except Exception as e:
        print(f"异常: {e}")

    finally:
        # ========== 阶段3：清理（无论正常退出还是异常都会执行） ==========
        if user_name:
            # 从在线列表中移除
            with lock:
                if user_name in clients:
                    del clients[user_name]
            # 广播更新用户列表 & 下线通知
            broadcast({'type': 'user_list', 'data': []})
            broadcast({'type': 'message', 'from': 'System', 'data': f'{user_name} 下线了', 'is_image': False})
        # 关闭 socket 连接
        conn.close()


# ============================================================
# 启动服务器
# ============================================================
def start_server():
    """启动 TCP 服务器，监听端口，等待客户端连接"""

    # 创建 TCP socket
    # AF_INET = IPv4 地址族
    # SOCK_STREAM = TCP 协议（面向连接、可靠传输）
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    # 绑定 IP 和端口
    server.bind((IP, PORT))

    # 开始监听，参数 10 是"等待队列"的最大长度
    # 意思是最多允许 10 个客户端同时排队等待连接
    server.listen(10)

    print(f"服务器启动，数据库已连接: {DB_PATH}")

    # 主循环：不断接受新的客户端连接
    while True:
        # accept() 会阻塞（暂停），直到有客户端连接进来
        # 返回：conn = 与该客户端的专属 socket，addr = 客户端地址
        conn, addr = server.accept()

        # 为每个客户端创建一个新线程来处理
        # target = 线程要执行的函数
        # args = 传给函数的参数
        t = threading.Thread(target=handle_client, args=(conn, addr))

        # setDaemon(True)：设为守护线程
        # 效果：当主线程（服务器）退出时，所有守护线程自动结束
        # 如果不设置，关闭服务器时子线程会继续运行导致进程无法退出
        t.setDaemon(True)

        # 启动线程
        t.start()


# Python 的入口写法：只有直接运行这个文件时才执行，被 import 时不执行
if __name__ == '__main__':
    start_server()
