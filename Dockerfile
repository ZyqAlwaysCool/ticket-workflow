FROM ubuntu:22.04

# 设置工作目录
WORKDIR /app

# 安装系统依赖和 Python 3.11
RUN apt-get update && apt-get install -y \
    ca-certificates \
    gnupg \
    lsb-release \
    && echo "deb https://mirrors.tuna.tsinghua.edu.cn/ubuntu/ $(lsb_release -cs) main restricted universe multiverse" > /etc/apt/sources.list.d/tuna.list \
    && echo "deb-src https://mirrors.tuna.tsinghua.edu.cn/ubuntu/ $(lsb_release -cs) main restricted universe multiverse" >> /etc/apt/sources.list.d/tuna.list \
    && apt-get update && apt-get install -y \
    python3.11 \
    python3.11-venv \
    python3.11-dev \
    python3-pip \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# 安装 uv
RUN curl -LsSf https://astral.sh/uv/install.sh | sh
ENV PATH="/root/.local/bin:$PATH"

# 使用本地镜像源
ENV UV_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/

# 创建虚拟环境
RUN uv venv /opt/venv --python=python3.11
ENV VIRTUAL_ENV=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# 安装依赖
COPY pyproject.toml uv.lock /app/
RUN uv sync --frozen --no-dev

# 复制源码
COPY . /app/

ENV PYTHONPATH=/app

ARG SVR_PORT=19999
ENV SVR_PORT=${SVR_PORT}
EXPOSE ${SVR_PORT}

# 默认启动命令（API）
CMD ["uv", "run", "main.py"]
