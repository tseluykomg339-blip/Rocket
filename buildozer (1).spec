[app]
title = Телеметрия ракеты
package.name = rockettelemetry
package.domain = org.rocket
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 1.0

# Зафиксированные версии: Python 3.14 с Kivy 2.3.0 не собирается
requirements = python3==3.11.5,hostpython3==3.11.5,kivy==2.3.0,pyjnius,android,usb4a,usbserial4a

orientation = portrait
fullscreen = 0

android.api = 33
android.minapi = 24
android.ndk = 25b
android.ndk_api = 24
android.archs = arm64-v8a
android.accept_sdk_license = True
android.permissions =

# Стабильная версия python-for-android
p4a.branch = v2024.01.21

[buildozer]
log_level = 2
warn_on_root = 0
