"""Состояния диалогов (FSM) для VK-бота."""
from vkbottle import BaseStateGroup


class Reg(BaseStateGroup):
    NAME = "reg_name"            # ждём имя, если ВК его не отдал
    GROUP = "reg_group"          # ждём номер отряда при первом входе


class OpenVote(BaseStateGroup):
    ANSWER = "open_answer"       # ждём свободный ответ


class AdminCreate(BaseStateGroup):
    NAME = "adm_name"            # ждём название события
    DESC = "adm_desc"            # ждём описание
    OPTIONS = "adm_options"      # ждём варианты голосования
    WORKSHOPS = "adm_workshops"  # ждём список мастер-классов


class AdminUpload(BaseStateGroup):
    WS_NAME = "up_ws_name"       # ждём название события для МК из файла
    WS_DESC = "up_ws_desc"       # ждём описание события
    WS_FILE = "up_ws_file"       # ждём файл с мастер-классами
    POLL_FILE = "up_poll_file"   # ждём файл с опросами


class EditUser(BaseStateGroup):
    SEARCH = "eu_search"         # ждём имя для поиска пользователя
    GROUP = "eu_group"           # ждём новый номер отряда
    NAME = "eu_name"             # ждём новое имя
