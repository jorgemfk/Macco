import socket, threading, time

class Movement:
    DIRECTIONS = {'forward': (0,20), 'back': (0,-20), 'left': (-20,0), 'right': (20,0), 'stop': (0,0)}
    def __init__(self):
        self.lock=threading.Lock(); self.sock=None; self.deadline=0; self.owner=None; self.last='stop'; self.status='sin conectar'; self.closed=False
        threading.Thread(target=self.watchdog,daemon=True).start()
    def send(self, direction):
        x,y=self.DIRECTIONS[direction]; cmd=f'CMD_MOVE#1#{x}#{y}#8#0\n'
        try:
            if self.sock is None: self.sock=socket.create_connection(('127.0.0.1',5002),timeout=.5)
            self.sock.sendall(cmd.encode()); self.status='enviado (sin ACK)'; self.last=direction
            print(cmd.strip(),flush=True)
        except OSError:
            if self.sock: self.sock.close()
            self.sock=None; self.status='error TCP'; raise
    def command(self, direction, owner):
        with self.lock:
            if direction=='stop':
                self.owner=None; self.deadline=0
                try: self.send('stop')
                except OSError: self.deadline=time.monotonic()+.2; raise
                return
            if self.owner not in (None,owner): raise ValueError('Otro navegador tiene el control')
            if self.deadline and self.owner is None: raise ValueError('Parada pendiente')
            self.owner=owner; self.deadline=time.monotonic()+1.0
            if self.last!=direction or self.sock is None:
                try: self.send(direction)
                except OSError: self.owner=None; self.deadline=time.monotonic()+.2; raise
    def watchdog(self):
        while not self.closed:
            time.sleep(.05)
            with self.lock:
                if self.deadline and time.monotonic()>=self.deadline:
                    self.owner=None
                    try: self.send('stop'); self.deadline=0
                    except OSError: self.deadline=time.monotonic()+.5
    def snapshot(self):
        with self.lock: return {'status':self.status,'last':self.last,'active':self.owner is not None,'stop_pending':bool(self.deadline and self.owner is None)}
    def close(self):
        with self.lock:
            self.closed=True
            if self.sock or self.deadline:
                try: self.send('stop')
                except OSError: pass
            if self.sock: self.sock.close(); self.sock=None
