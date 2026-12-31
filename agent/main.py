import logging
import sys
import os

# 添加父目录为sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from maa.agent.agent_server import AgentServer
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker

from logger_component import LOG_DIR, LoggerComponent


def main():
    # 注册组件前配置日志，避免普通 action.* logger 的警告回退到 stderr。
    LoggerComponent(logging.getLogger("action"))
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    # 避免 Agent 和主程序同时写入、轮转同一个 maafw.log。
    Tasker.set_log_dir(os.path.join(LOG_DIR, "agent"))

    import agent_file  # noqa: F401 - 导入时向 AgentServer 注册组件
    from action.combat.config.validate_config import validate_role_actions

    validate_role_actions()
    if len(sys.argv) > 1:
        socket_id = sys.argv[-1]
    else:
        socket_id = "AAAA"
    AgentServer.start_up(socket_id)
    AgentServer.join()
    AgentServer.shut_down()


if __name__ == "__main__":
    main()
