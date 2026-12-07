"""CLI startup entry; legacy orchestration lives in Application, not here."""
import sys

__all__ = ["DEMO_NETS", "main", "run_pipeline"]


def __getattr__(name):
    """
    Python 会回退调用这个 `__getattr__` 函数，此处用于做"转发"：
    把对外暴露的旧接口名按需代理到 `src.application.legacy_cli` 模块。

    这样做的目的通常有两个：
      1. 避免在模块导入时就引入 legacy_cli（延迟导入），
         防止循环导入、加快启动速度；
      2. 保持向后兼容，让旧的访问路径（如 `from 本模块 import DEMO_NETS`）
        依然可用。
    """
    # 只代理这两个白名单中的名字，其余属性一律视为不存在
    if name in ("DEMO_NETS", "run_pipeline"):
        # 真正需要时才导入，实现懒加载
        from src.application import legacy_cli
        # 从 legacy_cli 中取出同名属性并返回，等价于"转发"
        return getattr(legacy_cli, name)

    # 不在白名单内：按 Python 协议抛出 AttributeError，
    # 以便 hasattr / getattr(default) 等正常行为
    raise AttributeError(name)


def main():
    """
    程序主入口（CLI 与 GUI 的统一入口）。

    整体流程：
      1. 若不是在请求帮助（--help / -h），先做启动前准备（可能是许可证校验/初始化）；
      2. 解析 --license 参数（两种写法都支持）；
      3. 把 UI 启动器作为回调交给 legacy_cli，由它决定走命令行还是图形界面。
    """

    # ── 第 1 步：启动前准备（帮助模式跳过）───────────────────────────
    # any(...) 为 True 表示用户传了 --help 或 -h，此时不应做重操作，
    # 让下游 CLI 直接打印帮助信息即可（避免帮助信息被许可证检查阻断）。
    if not any(arg in ("--help", "-h") for arg in sys.argv[1:]):
        # 延迟导入：只有真正要走启动流程时才加载 bootstrap，
        # 一是让 --help 更快，二是避免潜在的循环导入 / 副作用
        from src.bootstrap import prepare_startup

        license_path = None
        args = sys.argv[1:]

        # 手工解析 license 参数，支持两种写法：
        #   --license=/path/to/lic  （等号形式）
        #   --license /path/to/lic  （空格形式）
        # 注意：只取最后一个出现的值（循环会覆盖），与 argparse 的默认行为一致
        for index, arg in enumerate(args):
            if arg.startswith("--license="):
                # 形如 --license=xxx，按第一个 '=' 切分，右侧即路径
                license_path = arg.split("=", 1)[1]
            elif arg == "--license" and index + 1 < len(args):
                # 形如 --license xxx，取紧随其后的一个参数作为路径
                # index + 1 < len(args) 保证后面确实还有值，避免越界
                license_path = args[index + 1]

        # 执行启动准备（初始化日志、加载配置、校验许可证等）
        # 若 license_path 为 None，表示没有显式指定，交由 prepare_startup 自行处理
        prepare_startup(license_path=license_path)

    # ── 第 2 步：导入 CLI 入口并注入 UI 启动器 ─────────────────────
    # 别名 run_cli 是为了和本函数的 main() 区分，避免递归/混淆
    from src.application.legacy_cli import main as run_cli

    def launch_ui():
        """
        UI 启动器回调（懒加载）。

        只有当 legacy_cli 决定进入图形界面模式时才会调用本函数，
        从而避免在纯 CLI 场景下加载整个 UI 模块（及其依赖）。
        真正的 GUI 框架（如 Qt）也在这一层才被引入。
        """
        from src.ui.main_window import MainWindow
        MainWindow().run()  # 构建主窗口并进入事件循环（阻塞直到关闭）

    # 把 UI 启动器交给 legacy_cli，由它根据参数选择运行模式：
    #   - 有子命令/参数 → 走命令行逻辑；
    #   - 无参数或 --ui  → 调用 launch_ui 启动图形界面。
    # 返回值（退出码）原样透传给调用方，方便 `sys.exit(main())` 使用。
    return run_cli(ui_launcher=launch_ui)


# ── 脚本入口守卫 ───────────────────────────────────────────────
# "直接运行"（python xxx.py）时才执行下面的代码；
# 若被 import 为模块，则不触发，避免导入时产生副作用。
if __name__ == "__main__":
    try:
        # 调用主入口函数：内部完成启动准备、参数解析，并返回退出码
        sys.exit(main())
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)   # 错误信息写入 stderr，不污染 stdout
        raise SystemExit(1) from exc
