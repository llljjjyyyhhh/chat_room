import socket
import threading
import json
import struct
import base64
import tkinter as tk
from tkinter import messagebox, scrolledtext, filedialog
import io
from PIL import Image, ImageTk

SERVER_IP = '127.0.0.1'
SERVER_PORT = 9999


class LoginWindow:
    def __init__(self, master, on_success):
        self.master = master
        self.on_success = on_success
        self.sock = None

        self.window = tk.Toplevel(master)
        self.window.title("登录/注册")
        self.window.geometry("300x200")
        self.window.protocol("WM_DELETE_WINDOW", master.quit)

        tk.Label(self.window, text="用户名:").pack(pady=5)
        self.entry_user = tk.Entry(self.window)
        self.entry_user.pack()

        tk.Label(self.window, text="密码:").pack(pady=5)
        self.entry_pwd = tk.Entry(self.window, show="*")
        self.entry_pwd.pack()

        btn_frame = tk.Frame(self.window)
        btn_frame.pack(pady=20)
        tk.Button(btn_frame, text="登录", command=self.do_login, width=10).pack(side=tk.LEFT, padx=10)
        tk.Button(btn_frame, text="注册", command=self.do_register, width=10).pack(side=tk.LEFT, padx=10)

    def connect_server(self):
        if self.sock:
            return True
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.connect((SERVER_IP, SERVER_PORT))
            return True
        except Exception as e:
            messagebox.showerror("连接错误", f"无法连接服务器: {e}")
            return False

    def send_req(self, req_type):
        u = self.entry_user.get().strip()
        p = self.entry_pwd.get().strip()
        if not u or not p:
            messagebox.showwarning("提示", "用户名和密码不能为空")
            return
        if not self.connect_server():
            return

        req = {'type': req_type, 'username': u, 'password': p}
        self.send_json(req)

        resp = self.recv_json()
        if resp and resp['type'] == 'auth_response':
            if resp['status'] == 'success':
                if req_type == 'login':
                    self.window.destroy()
                    self.on_success(self.sock, u)
                else:
                    messagebox.showinfo("成功", resp['message'] + "\n请点击登录")
            else:
                messagebox.showerror("失败", resp['message'])

    def do_login(self):
        self.send_req('login')

    def do_register(self):
        self.send_req('register')

    def send_json(self, data):
        json_bytes = json.dumps(data).encode('utf-8')
        header = struct.pack('>I', len(json_bytes))
        self.sock.sendall(header + json_bytes)

    def recv_json(self):
        try:
            header = self.sock.recv(4)
            data_len = struct.unpack('>I', header)[0]
            data = self.sock.recv(data_len)
            return json.loads(data.decode('utf-8'))
        except:
            return None


class ChatClient:
    def __init__(self, master):
        self.root = master
        self.root.withdraw()

        self.sock = None
        self.username = ""
        self.is_connected = False
        self.image_cache = []
        self.image_map = {}
        self.img_counter = 0
        self.private_target = None

        LoginWindow(self.root, self.on_login_success)

    def on_login_success(self, sock, username):
        self.sock = sock
        self.username = username
        self.is_connected = True

        self.root.deiconify()
        self.root.title(f"聊天室 - 用户: {self.username}")
        self.build_gui()
        threading.Thread(target=self.receive_loop, daemon=True).start()

    def build_gui(self):
        self.root.geometry("700x500")

        frame_left = tk.Frame(self.root)
        frame_left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.chat_box = scrolledtext.ScrolledText(frame_left, state=tk.DISABLED)
        self.chat_box.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        frame_input = tk.Frame(frame_left)
        frame_input.pack(fill=tk.X, padx=5, pady=5)

        self.entry_msg = tk.Entry(frame_input)
        self.entry_msg.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.entry_msg.bind("<Return>", self.send_text)

        tk.Button(frame_input, text="发送", command=self.send_text).pack(side=tk.RIGHT, padx=5)
        tk.Button(frame_input, text="图片", command=self.send_image).pack(side=tk.RIGHT, padx=5)

        frame_right = tk.Frame(self.root, width=150, bg="#f0f0f0")
        frame_right.pack(side=tk.RIGHT, fill=tk.Y)

        tk.Label(frame_right, text="在线用户").pack(pady=5)
        self.user_listbox = tk.Listbox(frame_right)
        self.user_listbox.pack(fill=tk.BOTH, expand=True, padx=5)

        tk.Button(frame_right, text="私聊选中", command=self.set_private).pack(pady=5)
        tk.Button(frame_right, text="回到群聊", command=self.back_to_broadcast).pack(pady=5)
        self.lbl_status = tk.Label(frame_right, text="当前: 群聊", fg="green")
        self.lbl_status.pack(pady=5)

    def send_json(self, data):
        try:
            json_bytes = json.dumps(data).encode('utf-8')
            header = struct.pack('>I', len(json_bytes))
            self.sock.sendall(header + json_bytes)
        except Exception as e:
            print(f"发送错误: {e}")

    def recv_json(self):
        try:
            header = self.sock.recv(4)
            if not header:
                return None
            data_len = struct.unpack('>I', header)[0]

            recv_size = 0
            data_bytes = b''
            while recv_size < data_len:
                chunk = self.sock.recv(min(data_len - recv_size, 4096))
                if not chunk:
                    break
                data_bytes += chunk
                recv_size += len(chunk)

            return json.loads(data_bytes.decode('utf-8'))
        except:
            return None

    def receive_loop(self):
        while self.is_connected:
            msg = self.recv_json()
            if not msg:
                break
            self.root.after(0, self.handle_message, msg)

    def handle_message(self, msg):
        type_ = msg['type']

        if type_ == 'user_list':
            self.user_listbox.delete(0, tk.END)
            for u in msg['data']:
                self.user_listbox.insert(tk.END, u)

        elif type_ == 'system':
            self.log_msg("System", msg['data'], 'blue')

        elif type_ in ['message', 'private']:
            sender = msg['from']
            is_img = msg.get('is_image', False)
            color = 'purple' if type_ == 'private' else 'black'
            title = f"{sender}:" if type_ == 'message' else f"[私]{sender}:"

            if is_img:
                self.log_msg(title, "[图片]", color)
                self.show_img(msg['data'])
            else:
                self.log_msg(title, msg['data'], color)

    def log_msg(self, title, content, color):
        self.chat_box.config(state=tk.NORMAL)
        self.chat_box.insert(tk.END, title + " ", 'gray')
        self.chat_box.insert(tk.END, content + "\n", color)
        self.chat_box.tag_config('gray', foreground='gray')
        self.chat_box.tag_config('black', foreground='black')
        self.chat_box.tag_config('blue', foreground='blue')
        self.chat_box.tag_config('purple', foreground='purple')
        self.chat_box.see(tk.END)
        self.chat_box.config(state=tk.DISABLED)

    def show_img(self, b64_str):
        try:
            img_data = base64.b64decode(b64_str)
            pil_image = Image.open(io.BytesIO(img_data))

            thumb = pil_image.copy()
            thumb.thumbnail((200, 200), Image.LANCZOS)
            photo = ImageTk.PhotoImage(thumb)
            self.image_cache.append(photo)

            self.img_counter += 1
            tag_name = f"img_tag_{self.img_counter}"
            self.image_map[tag_name] = b64_str

            self.chat_box.config(state=tk.NORMAL)
            self.chat_box.image_create(tk.END, image=photo, padx=5, pady=5)

            current_index = self.chat_box.index(tk.END + "-2c")
            self.chat_box.tag_add(tag_name, current_index)
            self.chat_box.tag_bind(tag_name, "<Double-Button-1>",
                                   lambda event, t=tag_name: self.open_large_image(event, t))
            self.chat_box.tag_config(tag_name, cursor="hand2")

            self.chat_box.insert(tk.END, "\n")
            self.chat_box.see(tk.END)
            self.chat_box.config(state=tk.DISABLED)
        except Exception as e:
            print(f"图片处理错误: {e}")

    def open_large_image(self, event, tag_name):
        b64_str = self.image_map.get(tag_name)
        if not b64_str:
            return
        try:
            top = tk.Toplevel(self.root)
            top.title("查看大图")

            pil_image = Image.open(io.BytesIO(base64.b64decode(b64_str)))

            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            if pil_image.width > sw * 0.9 or pil_image.height > sh * 0.9:
                pil_image.thumbnail((sw * 0.9, sh * 0.9), Image.LANCZOS)

            photo = ImageTk.PhotoImage(pil_image)
            label = tk.Label(top, image=photo)
            label.image = photo
            label.pack()

            tk.Button(top, text="保存图片到本地",
                      command=lambda: self.save_image_local(pil_image)).pack(pady=5)
        except Exception as e:
            messagebox.showerror("错误", f"无法打开图片: {e}")

    def save_image_local(self, pil_image):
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

    def send_text(self, event=None):
        txt = self.entry_msg.get().strip()
        if not txt:
            return

        req = {
            'type': 'private' if self.private_target else 'broadcast',
            'data': txt,
            'is_image': False
        }
        if self.private_target:
            req['to'] = self.private_target

        self.send_json(req)

        if self.private_target:
            self.log_msg(f"[我->{self.private_target}]", txt, 'purple')

        self.entry_msg.delete(0, tk.END)

    def send_image(self):
        path = filedialog.askopenfilename(filetypes=[("IMG", "*.png;*.gif")])
        if not path:
            return
        try:
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()

            req = {
                'type': 'private' if self.private_target else 'broadcast',
                'data': b64,
                'is_image': True
            }
            if self.private_target:
                req['to'] = self.private_target

            self.send_json(req)

            if self.private_target:
                self.log_msg(f"[我->{self.private_target}]", "[图片]", 'purple')
                self.show_img(b64)
        except:
            pass

    def set_private(self):
        sel = self.user_listbox.curselection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表中选择一个用户")
            return
        t = self.user_listbox.get(sel[0])
        if t == self.username:
            return
        self.private_target = t
        self.lbl_status.config(text=f"私聊: {t}", fg="red")

    def back_to_broadcast(self):
        self.private_target = None
        self.user_listbox.selection_clear(0, tk.END)
        self.lbl_status.config(text="当前: 群聊", fg="green")


if __name__ == '__main__':
    root = tk.Tk()
    client = ChatClient(root)
    root.mainloop()
