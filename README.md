# 聊天室项目

一个基于 Python + Tkinter 的多人聊天室应用，支持群聊、私聊和图片收发。

## 功能特性

- 用户注册/登录认证
- 群聊消息广播
- 私聊功能
- 图片发送与接收
- 在线用户列表
- 聊天记录存储（SQLite）

## 技术栈

- Python 3.x
- Tkinter (GUI)
- Socket (网络通信)
- SQLite (数据存储)
- Pillow (图片处理)

## 安装依赖

```bash
pip install pillow
```

## 使用方法

1. 启动服务器：
```bash
python server.py
```

2. 启动客户端（可启动多个）：
```bash
python client.py
```

## 项目结构

```
chatroom-github/
├── server.py      # 服务端代码
├── client.py      # 客户端代码
├── README.md      # 项目说明
└── .gitignore     # Git 忽略文件
```

## 注意事项

- 服务器默认监听 `0.0.0.0:9999`，局域网内可访问
- 客户端默认连接 `127.0.0.1:9999`，如需连接其他服务器请修改 `client.py` 中的 `SERVER_IP`
