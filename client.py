# ============================================================
# client.py - 聊天室客户端
# 功能：登录/注册界面 + 聊天主界面（群聊、私聊、图片收发）
# GUI 框架：Tkinter（Python 内置的图形界面库）
# ============================================================

# --- 导入模块 ---
import socket       # 网络通信
import threading    # 多线程（用于后台接收消息）
import json         # JSON 序列化
import struct       # 打包/解包二进制数据（消息长度头）
import base64       # Base64 编码（把图片二进制数据转成文本，方便放进 JSON）
import tkinter as tk  # Python 内置 GUI 库，tk 是常用别名
from tkinter import messagebox, scrolledtext, filedialog
# messagebox   - 弹出提示框（如"登录成功"）
# scrolledtext - 带滚动条的文本框（聊天记录区域）
# filedialog   - 文件选择对话框（选图片用）

import io                    # 处理内存中的二进制流（把 bytes 当文件用）
from PIL import Image, ImageTk  # Pillow 图片处理库
# Image    - 打开、缩放、保存图片
# ImageTk  - 把 PIL 图片转成 Tkinter 能显示的格式

# --- 服务器地址配置（要和 server.py 一致） ---
SERVER_IP = '127.0.0.1'
SERVER_PORT = 9999


# ============================================================
# 登录窗口类
# ============================================================
class LoginWindow:
    def __init__(self, master, on_success):
        """
        master:     主窗口对象（Tk 实例）
        on_success: 登录成功后的回调函数，签名为 on_success(socket, username)
        """
        self.master = master
        self.on_success = on_success  # 保存回调，登录成功后调用它把 socket 传给主窗口
        self.sock = None              # 与服务器的 socket 连接（初始为空，连接后赋值）

        # --- 创建登录窗口 ---
        # Toplevel 是"子窗口"，依附于 master 主窗口
        self.window = tk.Toplevel(master)
        self.window.title("登录/注册")
        self.window.geometry("300x200")  # 窗口大小：宽300 高200
        # 用户点击窗口右上角 X 时，退出整个程序
        self.window.protocol("WM_DELETE_WINDOW", master.quit)

        # --- 布局：用户名输入 ---
        # Label = 文本标签，Entry = 输入框
        # pack() 是布局方式之一，按顺序从上往下排列
        # pady=5 表示上下各留 5 像素的间距
        tk.Label(self.window, text="用户名:").pack(pady=5)
        self.entry_user = tk.Entry(self.window)
        self.entry_user.pack()

        # --- 布局：密码输入 ---
        # show="*" 让输入的字符显示为星号（密码遮挡）
        tk.Label(self.window, text="密码:").pack(pady=5)
        self.entry_pwd = tk.Entry(self.window, show="*")
        self.entry_pwd.pack()

        # --- 布局：按钮区域 ---
        # Frame 是容器，把两个按钮放在同一行
        btn_frame = tk.Frame(self.window)
        btn_frame.pack(pady=20)

        # command 参数：点击按钮时调用的函数
        # side=tk.LEFT：在容器内靠左排列
        tk.Button(btn_frame, text="登录", command=self.do_login, width=10).pack(side=tk.LEFT, padx=10)
        tk.Button(btn_frame, text="注册", command=self.do_register, width=10).pack(side=tk.LEFT, padx=10)

    def connect_server(self):
        """连接服务器（只连一次，已连接则跳过）"""
        if self.sock: return True  # 已经连接过了
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.connect((SERVER_IP, SERVER_PORT))  # 发起 TCP 连接
            return True
        except Exception as e:
            messagebox.showerror("连接错误", f"无法连接服务器: {e}")
            return False

    def send_req(self, req_type):
        """
        发送认证请求（登录或注册）
        req_type: 'login' 或 'register'
        """
        # .get() 获取输入框内容，.strip() 去掉首尾空格
        u = self.entry_user.get().strip()
        p = self.entry_pwd.get().strip()
        if not u or not p:
            messagebox.showwarning("提示", "用户名和密码不能为空")
            return

        # 确保已连接服务器
        if not self.connect_server(): return

        # 构造请求字典并发送
        req = {'type': req_type, 'username': u, 'password': p}
        self.send_json(req)

        # 阻塞等待服务器响应
        resp = self.recv_json()
        if resp and resp['type'] == 'auth_response':
            if resp['status'] == 'success':
                if req_type == 'login':
                    # 登录成功：关闭登录窗口，调用回调函数进入聊天界面
                    self.window.destroy()
                    self.on_success(self.sock, u)
                else:
                    # 注册成功：提示用户去点登录
                    messagebox.showinfo("成功", resp['message'] + "\n请点击登录")
            else:
                messagebox.showerror("失败", resp['message'])

    def do_login(self):
        """登录按钮的点击事件"""
        self.send_req('login')

    def do_register(self):
        """注册按钮的点击事件"""
        self.send_req('register')

    def send_json(self, data):
        """发送 JSON 数据（带4字节长度头），和服务端的 send_json 逻辑一样"""
        json_bytes = json.dumps(data).encode('utf-8')
        header = struct.pack('>I', len(json_bytes))
        self.sock.sendall(header + json_bytes)

    def recv_json(self):
        """接收 JSON 数据（简化版，登录阶段数据量小，一次 recv 就够了）"""
        try:
            header = self.sock.recv(4)
            data_len = struct.unpack('>I', header)[0]
            data = self.sock.recv(data_len)
            return json.loads(data.decode('utf-8'))
        except:
            return None


# ============================================================
# 聊天主窗口类
# ============================================================
class ChatClient:
    def __init__(self, master):
        """
        master: Tk 根窗口
        """
        self.root = master
        self.root.withdraw()  # withdraw() = 隐藏窗口。先隐藏主窗口，等登录成功后再显示

        # --- 初始化属性 ---
        self.sock = None          # socket 连接（登录成功后由回调赋值）
        self.username = ""        # 当前登录的用户名
        self.is_connected = False # 是否已连接

        self.image_cache = []     # 【重要】存储所有缩略图的引用
        # 为什么需要这个？Tkinter 的 PhotoImage 对象如果没有变量引用它，
        # Python 的垃圾回收机制会自动销毁它，图片就会从界面上消失变成空白。
        # 所以必须把每张图片存到列表里"保持引用"。

        self.image_map = {}       # 存原图的 base64 数据：{tag名称: base64字符串}
        self.img_counter = 0      # 图片计数器，用来给每张图片生成唯一的 tag 名

        # 弹出登录窗口（传入回调函数）
        LoginWindow(self.root, self.on_login_success)

    def on_login_success(self, sock, username):
        """
        登录成功后的回调函数
        由 LoginWindow 在登录成功时调用，把 socket 和用户名传过来
        """
        self.sock = sock
        self.username = username
        self.is_connected = True

        self.root.deiconify()  # deiconify() = 显示之前隐藏的窗口
        self.root.title(f"聊天室 - 用户: {self.username}")
        self.build_gui()  # 构建聊天界面

        # 启动后台线程持续接收服务器消息
        # daemon=True：守护线程，主窗口关闭时自动结束
        threading.Thread(target=self.receive_loop, daemon=True).start()

    # ============================================================
    # 构建聊天界面
    # ============================================================
    def build_gui(self):
        """构建聊天窗口的所有 GUI 组件"""
        self.root.geometry("700x500")

        # ---- 左侧区域：聊天记录 + 输入框 ----
        frame_left = tk.Frame(self.root)
        frame_left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        # fill=tk.BOTH：水平和垂直方向都填满
        # expand=True：窗口拉大时，这个区域也跟着变大

        # 聊天记录显示区（带滚动条的文本框）
        # state=tk.DISABLED：设为只读，用户不能直接在里面打字
        self.chat_box = scrolledtext.ScrolledText(frame_left, state=tk.DISABLED)
        self.chat_box.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # 输入区域
        frame_input = tk.Frame(frame_left)
        frame_input.pack(fill=tk.X, padx=5, pady=5)

        # 消息输入框
        self.entry_msg = tk.Entry(frame_input)
        self.entry_msg.pack(side=tk.LEFT, fill=tk.X, expand=True)
        # bind("<Return>", ...) 绑定回车键事件，按回车就发送消息
        self.entry_msg.bind("<Return>", self.send_text)

        # 发送按钮和图片按钮
        tk.Button(frame_input, text="发送", command=self.send_text).pack(side=tk.RIGHT, padx=5)
        tk.Button(frame_input, text="图片", command=self.send_image).pack(side=tk.RIGHT, padx=5)

        # ---- 右侧区域：在线用户列表 ----
        frame_right = tk.Frame(self.root, width=150, bg="#f0f0f0")
        frame_right.pack(side=tk.RIGHT, fill=tk.Y)

        tk.Label(frame_right, text="在线用户").pack(pady=5)
        # Listbox = 列表框，显示所有在线用户
        self.user_listbox = tk.Listbox(frame_right)
        self.user_listbox.pack(fill=tk.BOTH, expand=True, padx=5)

        # 私聊/群聊切换按钮
        tk.Button(frame_right, text="私聊选中", command=self.set_private).pack(pady=5)
        tk.Button(frame_right, text="回到群聊", command=self.back_to_broadcast).pack(pady=5)
        # 状态标签：显示当前是群聊还是私聊模式
        self.lbl_status = tk.Label(frame_right, text="当前: 群聊", fg="green")
        self.lbl_status.pack(pady=5)
        self.private_target = None  # 私聊目标用户名，None 表示群聊模式


    # ============================================================
    # 网络通信方法
    # ============================================================
    def send_json(self, data):
        """发送 JSON 数据（带长度头），和服务端逻辑一样"""
        try:
            json_bytes = json.dumps(data).encode('utf-8')
            header = struct.pack('>I', len(json_bytes))
            self.sock.sendall(header + json_bytes)
        except Exception as e:
            print(f"发送错误: {e}")

    def recv_json(self):
        """接收 JSON 数据（完整版，循环读取保证大数据也能收全）"""
        try:
            header = self.sock.recv(4)
            if not header: return None
            data_len = struct.unpack('>I', header)[0]

            recv_size = 0
            data_bytes = b''
            while recv_size < data_len:
                chunk = self.sock.recv(min(data_len - recv_size, 4096))
                if not chunk: break
                data_bytes += chunk
                recv_size += len(chunk)

            return json.loads(data_bytes.decode('utf-8'))
        except:
            return None

    # ============================================================
    # 消息接收循环（在后台线程中运行）
    # ============================================================
    def receive_loop(self):
        """
        持续从服务器接收消息的循环
        运行在守护线程中，不会阻塞 GUI
        """
        while self.is_connected:
            msg = self.recv_json()
            if not msg: break  # 服务器断开了

            # 【关键】root.after(0, func, args) 的作用：
            # Tkinter 不是线程安全的！不能在子线程里直接操作 GUI 组件。
            # after(0, ...) 会把函数调用"投递"到主线程的事件队列中，
            # 由主线程在下一次事件循环时执行，这样就安全了。
            self.root.after(0, self.handle_message, msg)

    # ============================================================
    # 消息处理（在主线程中执行）
    # ============================================================
    def handle_message(self, msg):
        """
        根据消息类型分发处理
        msg: 服务器发来的消息字典
        """
        type_ = msg['type']

        if type_ == 'user_list':
            # 更新在线用户列表
            self.user_listbox.delete(0, tk.END)  # 先清空列表
            for u in msg['data']:
                self.user_listbox.insert(tk.END, u)  # 逐个添加用户名

        elif type_ == 'system':
            # 系统消息（如"欢迎进入聊天室"、"xxx 上线了"）
            self.log_msg("System", msg['data'], 'blue')

        elif type_ in ['message', 'private']:
            # 聊天消息（群聊或私聊）
            sender = msg['from']
            is_img = msg.get('is_image', False)
            color = 'purple' if type_ == 'private' else 'black'  # 私聊用紫色，群聊用黑色
            title = f"{sender}:" if type_ == 'message' else f"[私]{sender}:"

            if is_img:
                self.log_msg(title, "[图片]", color)
                self.show_img(msg['data'])  # 显示图片缩略图
            else:
                self.log_msg(title, msg['data'], color)

    # ============================================================
    # 聊天记录显示
    # ============================================================
    def log_msg(self, title, content, color):
        """
        在聊天框中追加一条消息
        title:   发送者标题，如 "张三:" 或 "[私]李四:"
        content: 消息内容
        color:   文字颜色
        """
        # 先解锁文本框（因为平时是 DISABLED 只读状态）
        self.chat_box.config(state=tk.NORMAL)
        # 插入标题（灰色）和内容（指定颜色）
        # 第二个参数 'gray'/'black' 等是 tag 名称，用来设置文字样式
        self.chat_box.insert(tk.END, title + " ", 'gray')
        self.chat_box.insert(tk.END, content + "\n", color)
        # 配置各个 tag 的颜色
        self.chat_box.tag_config('gray', foreground='gray')
        self.chat_box.tag_config('black', foreground='black')
        self.chat_box.tag_config('blue', foreground='blue')
        self.chat_box.tag_config('purple', foreground='purple')
        # 自动滚动到最新消息
        self.chat_box.see(tk.END)
        # 重新锁定为只读
        self.chat_box.config(state=tk.DISABLED)


    # ============================================================
    # 图片显示相关
    # ============================================================
    def show_img(self, b64_str):
        """
        在聊天框中显示一张图片的缩略图（可双击查看大图）
        b64_str: 图片的 Base64 编码字符串
        """
        try:
            # 第1步：Base64 解码 → 二进制数据 → PIL 图片对象
            img_data = base64.b64decode(b64_str)       # Base64 字符串 → bytes
            image_stream = io.BytesIO(img_data)        # bytes 包装成"文件流"
            pil_image = Image.open(image_stream)       # 用 PIL 打开图片

            # 第2步：生成缩略图（最大 200x200，保持比例缩放）
            thumb_size = (200, 200)
            thumb_image = pil_image.copy()             # 复制一份，不修改原图
            thumb_image.thumbnail(thumb_size, Image.LANCZOS)  # LANCZOS 是高质量缩放算法
            photo = ImageTk.PhotoImage(thumb_image)    # 转成 Tkinter 能用的图片格式

            # 第3步：保持引用（防止被垃圾回收导致图片消失）
            self.image_cache.append(photo)

            # 第4步：生成唯一的 tag 名称（用于绑定点击事件）
            self.img_counter += 1
            tag_name = f"img_tag_{self.img_counter}"

            # 第5步：保存原图数据（双击查看大图时需要）
            self.image_map[tag_name] = b64_str

            # 第6步：在聊天框中插入图片
            self.chat_box.config(state=tk.NORMAL)
            # image_create 在文本框中插入一张图片（占一个字符的位置）
            self.chat_box.image_create(tk.END, image=photo, padx=5, pady=5)

            # 获取图片插入位置的索引，给它添加 tag
            current_index = self.chat_box.index(tk.END + "-2c")
            self.chat_box.tag_add(tag_name, current_index)

            # 第7步：绑定双击事件
            # lambda 中用 t=tag_name 捕获当前值（避免闭包陷阱）
            self.chat_box.tag_bind(tag_name, "<Double-Button-1>",
                                   lambda event, t=tag_name: self.open_large_image(event, t))

            # 第8步：鼠标悬停在图片上时变成手型光标（提示可点击）
            self.chat_box.tag_config(tag_name, cursor="hand2")

            self.chat_box.insert(tk.END, "\n")
            self.chat_box.see(tk.END)
            self.chat_box.config(state=tk.DISABLED)

        except Exception as e:
            print(f"图片处理错误: {e}")

    def open_large_image(self, event, tag_name):
        """
        双击缩略图时弹出大图窗口
        event:    Tkinter 事件对象（双击事件自动传入）
        tag_name: 图片的唯一标识，用来从 image_map 中找到原图数据
        """
        b64_str = self.image_map.get(tag_name)
        if not b64_str:
            return

        try:
            # 创建新的弹出窗口
            top = tk.Toplevel(self.root)
            top.title("查看大图")

            # 解码并加载原图
            img_data = base64.b64decode(b64_str)
            image_stream = io.BytesIO(img_data)
            pil_image = Image.open(image_stream)

            # 如果图片太大，缩放到屏幕的 90% 以内
            screen_width = self.root.winfo_screenwidth()
            screen_height = self.root.winfo_screenheight()
            if pil_image.width > screen_width * 0.9 or pil_image.height > screen_height * 0.9:
                pil_image.thumbnail((screen_width * 0.9, screen_height * 0.9), Image.LANCZOS)

            photo = ImageTk.PhotoImage(pil_image)

            # 显示图片
            label = tk.Label(top, image=photo)
            label.image = photo  # 保持引用！不然图片会消失
            label.pack()

            # 保存按钮
            btn_save = tk.Button(top, text="保存图片到本地",
                                 command=lambda: self.save_image_local(pil_image))
            btn_save.pack(pady=5)

        except Exception as e:
            messagebox.showerror("错误", f"无法打开图片: {e}")

    def save_image_local(self, pil_image):
        """弹出文件保存对话框，把图片保存到本地"""
        file_path = filedialog.asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("JPG", "*.jpg")]
        )
        if file_path:
            try:
                pil_image.save(file_path)
                messagebox.showinfo("成功", "图片已保存！")
            except Exception as e:
                messagebox.showerror("失败", str(e))


    # ============================================================
    # 消息发送
    # ============================================================
    def send_text(self, event=None):
        """
        发送文字消息
        event: 键盘事件（按回车时传入），按钮点击时为 None
        """
        txt = self.entry_msg.get().strip()
        if not txt: return  # 空消息不发送

        # 根据当前模式构造请求
        # private_target 有值 → 私聊模式，否则 → 群聊模式
        req = {
            'type': 'private' if self.private_target else 'broadcast',
            'data': txt,
            'is_image': False
        }
        if self.private_target:
            req['to'] = self.private_target  # 私聊需要指定目标用户

        self.send_json(req)

        # 私聊时在本地显示自己发的消息（服务器不会回传给发送者）
        if self.private_target:
            self.log_msg(f"[我->{self.private_target}]", txt, 'purple')

        # 清空输入框
        self.entry_msg.delete(0, tk.END)

    def send_image(self):
        """发送图片：选择文件 → 读取 → Base64 编码 → 发送"""
        # 弹出文件选择对话框，只允许选 png 和 gif
        path = filedialog.askopenfilename(filetypes=[("IMG", "*.png;*.gif")])
        if not path: return  # 用户取消了选择

        try:
            # 读取图片文件的二进制内容，转成 Base64 字符串
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
            # "rb" = read binary（以二进制模式读取）
            # b64encode() 返回 bytes，.decode() 转成 str 才能放进 JSON

            req = {
                'type': 'private' if self.private_target else 'broadcast',
                'data': b64,
                'is_image': True
            }
            if self.private_target:
                req['to'] = self.private_target

            self.send_json(req)

            # 私聊时本地显示
            if self.private_target:
                self.log_msg(f"[我->{self.private_target}]", "[图片]", 'purple')
                self.show_img(b64)
        except:
            pass

    # ============================================================
    # 私聊/群聊模式切换
    # ============================================================
    def set_private(self):
        """点击"私聊选中"按钮：把选中的用户设为私聊目标"""
        sel = self.user_listbox.curselection()  # 获取列表框中被选中的项的索引
        if not sel:
            messagebox.showinfo("提示", "请先在列表中选择一个用户")
            return
        t = self.user_listbox.get(sel[0])  # 获取选中项的文本（用户名）
        if t == self.username: return      # 不能跟自己私聊
        self.private_target = t
        self.lbl_status.config(text=f"私聊: {t}", fg="red")

    def back_to_broadcast(self):
        """点击"回到群聊"按钮：清除私聊目标，回到群聊模式"""
        self.private_target = None
        self.user_listbox.selection_clear(0, tk.END)  # 取消列表框的选中状态
        self.lbl_status.config(text="当前: 群聊", fg="green")


# ============================================================
# 程序入口
# ============================================================
if __name__ == '__main__':
    root = tk.Tk()              # 创建 Tkinter 根窗口
    client = ChatClient(root)   # 创建聊天客户端实例
    root.mainloop()             # 启动 Tkinter 事件循环（程序在这里"运转"，直到窗口关闭）
