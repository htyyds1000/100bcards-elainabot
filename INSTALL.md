# 安装（重要：目录名必须是 `bcards100`）

ElainaBot 把 `plugins/` 下的**目录名**当作 Python 包名导入，所以：

- ✅ 合法：`bcards100`、`b_cards`、`bcards2`
- ❌ 非法：`100bcards-elainabot-main`（连字符）、`100bcards`（数字开头）、带空格/中文

最终路径必须是：

```
<ElainaBot>/plugins/bcards100/main.py
```

## 方式 A：只复制插件本体（推荐）

```bash
git clone https://github.com/htyyds1000/100bcards-elainabot.git /tmp/bcards
cp -r /tmp/bcards/bcards100 <ElainaBot>/plugins/
rm -rf /tmp/bcards
pip install -r <ElainaBot>/plugins/bcards100/requirements.txt
```

## 方式 B：下载 zip 后改名

```bash
cd <ElainaBot>/plugins
unzip 100bcards-elainabot-main.zip        # 得到 100bcards-elainabot-main/
cp -r 100bcards-elainabot-main/bcards100 .
rm -rf 100bcards-elainabot-main
```

## 方式 C：把已有目录改名

```bash
cd <ElainaBot>/plugins
mv 100bcards-elainabot-main bcards100
```

## 验证

```bash
cd <ElainaBot>
python3 -c "import plugins.bcards100.main as m; print('OK', m.__plugin_meta__['name'])"
# 期望输出：OK 1000亿分之一
```

启动后私聊或群里 @机器人 发 `/帮助` 即可。首次运行会在 `plugins/bcards100/data/` 生成 `config.yaml` 与 `saves.db`。
