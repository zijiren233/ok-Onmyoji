"""调试模式启动入口（开启框架 debug 开关），装配逻辑见 src/bootstrap.py。"""
from src.bootstrap import main

if __name__ == '__main__':
    main(debug=True)
