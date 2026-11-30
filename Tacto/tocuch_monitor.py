import time
import os
import RPi.GPIO as GPIO

TOUCH_PIN = 21
FLAG_FILE = "/tmp/touch_event_21"

GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)
GPIO.setup(TOUCH_PIN, GPIO.IN, pull_up_down=GPIO.PUD_UP)

def is_touch_stable(pin, checks=5, delay=0.01):
    """
    HIGH estable ~50 ms
    """
    for _ in range(checks):
        if GPIO.input(pin) != True:
            return False
        time.sleep(delay)
    return True

def wait_release_stable(pin, stable_time=0.7, poll=0.01, timeout=10.0):
    """
    Espera LOW continuo por stable_time
    """
    start = time.time()
    low_since = None

    while True:
        state = GPIO.input(pin)

        if state == False:
            if low_since is None:
                low_since = time.time()
            elif (time.time() - low_since) >= stable_time:
                return True
        else:
            low_since = None

        if timeout is not None and (time.time() - start) > timeout:
            return False

        time.sleep(poll)

print("Touch monitor iniciado")

try:
    while True:
        if GPIO.input(TOUCH_PIN) == True:
            if is_touch_stable(TOUCH_PIN, checks=5, delay=0.01):
                print("TOUCH vlido detectado")

                # Crear bandera solo si no existe
                if not os.path.exists(FLAG_FILE):
                    with open(FLAG_FILE, "w") as f:
                        f.write(str(time.time()))
                    print("Evento enviado:", FLAG_FILE)
                else:
                    print("Bandera ya existe, no se duplica")

                # Esperar liberacin estable antes de permitir otro evento
                wait_release_stable(TOUCH_PIN, stable_time=0.7, poll=0.01, timeout=10.0)

                # pequeo cooldown extra
                time.sleep(0.2)

        time.sleep(0.02)

except KeyboardInterrupt:
    print("Saliendo touch monitor")

finally:
    GPIO.cleanup()
    
