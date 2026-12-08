"""Qt signals deliver worker results; cancellation scopes never access widgets."""
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from src.infrastructure.cancellation import CancellationToken, task_scope, TaskCancelled


class WorkerSignals(QObject):
    outcome=Signal(str,bool,object)
    progress=Signal(str,str)


class Worker(QRunnable):
    def __init__(self, key, work, token, signals):
        super().__init__()
        self.key,self.work,self.token,self.signals=key,work,token,signals

    def run(self):
        try:
            with task_scope(self.token):
                value=self.work(lambda text:self.signals.progress.emit(self.key,str(text)))
                self.token.check()
            self.signals.outcome.emit(self.key,True,value)
        except BaseException as exc:
            if not isinstance(exc,TaskCancelled):
                from src.infrastructure.diagnostics import log_exception
                log_exception("Qt task "+self.key,type(exc),exc,exc.__traceback__)
            self.signals.outcome.emit(self.key,False,str(exc))


class QtTasks(QObject):
    changed=Signal()
    progress=Signal(str,str)

    def __init__(self, parent=None, expires=None, *, max_workers=4, max_pending=16):
        super().__init__(parent)
        if type(max_workers) is not int or not 1<=max_workers<=32:
            raise ValueError("Qt任务 max_workers 必须为1..32的整数")
        if type(max_pending) is not int or not 1<=max_pending<=1024:
            raise ValueError("Qt任务 max_pending 必须为1..1024的整数")
        self.max_pending=max_pending
        self.pool=QThreadPool(self)
        self.pool.setMaxThreadCount(max_workers)
        self.signals=WorkerSignals(self)
        self.signals.outcome.connect(self._receive)
        self.signals.progress.connect(self.progress)
        self.pending={}
        self.expires=expires
        self.callback_errors=[]

    def submit(self,key,work,done,failed):
        if key in self.pending or len(self.pending)>=self.max_pending:
            return False
        token=CancellationToken(self.expires)
        token.isolate_parsers=True  # source GUI gets the same bounded parsers as EXE
        self.pending[key]=(token,done,failed)
        self.changed.emit()
        try:
            self.pool.start(Worker(key,work,token,self.signals))
        except Exception:
            self.pending.pop(key,None)
            self.changed.emit()
            raise
        return True

    def cancel(self):
        for token,_,_ in self.pending.values():
            token.cancel()

    def _receive(self,key,ok,value):
        record=self.pending.pop(key,None)
        if record:
            token,done,failed=record
            try:
                token.check()
            except TaskCancelled as exc:
                ok,value=False,str(exc)
            try:
                (done if ok else failed)(value)
            except Exception as exc:
                from src.infrastructure.diagnostics import log_exception
                log_exception("Qt callback "+key,type(exc),exc,exc.__traceback__)
                self.callback_errors.append(str(exc))
                if ok:
                    try:
                        failed("结果显示失败；没有将其作为已验证结果："+str(exc))
                    except Exception as callback_exc:
                        log_exception("Qt failure callback "+key,type(callback_exc),callback_exc,callback_exc.__traceback__)
                        self.callback_errors.append(str(callback_exc))
            finally:
                self.changed.emit()
