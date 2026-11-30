
import ydlidar
import math
import time

ydlidar.os_init()

laser = ydlidar.CYdLidar()

# Configuracn oficial Tmini Plus
laser.setlidaropt(ydlidar.LidarPropSerialPort, "/dev/ttyUSB0")
laser.setlidaropt(ydlidar.LidarPropSerialBaudrate, 230400)
laser.setlidaropt(ydlidar.LidarPropLidarType, ydlidar.TYPE_TRIANGLE)
laser.setlidaropt(ydlidar.LidarPropDeviceType, ydlidar.YDLIDAR_TYPE_SERIAL)
laser.setlidaropt(ydlidar.LidarPropScanFrequency, 10.0)
laser.setlidaropt(ydlidar.LidarPropSampleRate, 4)
laser.setlidaropt(ydlidar.LidarPropSingleChannel, False)
laser.setlidaropt(ydlidar.LidarPropMaxAngle, 180.0)
laser.setlidaropt(ydlidar.LidarPropMinAngle, -180.0)
laser.setlidaropt(ydlidar.LidarPropMaxRange, 16.0)
laser.setlidaropt(ydlidar.LidarPropMinRange, 0.02)
laser.setlidaropt(ydlidar.LidarPropIntenstiy, True)

try:
    if not laser.initialize():
        raise RuntimeError("Error al inicializar LiDAR")

    if not laser.turnOn():
        raise RuntimeError("Error al iniciar escaneo")

    scan = ydlidar.LaserScan()

    ultimo_reporte = 0

    while ydlidar.os_isOk():

        if laser.doProcessSimple(scan):

            puntos = []

            for i in range(scan.points.size()):

                p = scan.points[i]

                distancia = p.range

                if not 0.02 <= distancia <= 16.0:
                    continue

                angulo = math.degrees(p.angle) % 360

                x = distancia * math.cos(p.angle)
                y = distancia * math.sin(p.angle)

                puntos.append({
                    "angulo": round(angulo, 2),
                    "distancia": round(distancia, 3),
                    "x": round(x, 3),
                    "y": round(y, 3),
                    "intensidad": p.intensity
                })

            # Mostrar resultados una vez por segundo
            if time.monotonic() - ultimo_reporte >= 1:

                print("\n-----------------------------")
                print("Puntos validos:", len(puntos))

                if puntos:

                    cercano = min(
                        puntos,
                        key=lambda p: p["distancia"]
                    )

                    print("Obstaculo mas cercano:")
                    print(cercano)

                    print("\nPrimeros 5 puntos:")

                    for punto in puntos[:5]:
                        print(punto)

                ultimo_reporte = time.monotonic()

        else:
            print("Error de lectura")
            time.sleep(0.05)

except KeyboardInterrupt:
    print("\nEscaneo detenido")

finally:
    laser.turnOff()
    laser.disconnecting()
