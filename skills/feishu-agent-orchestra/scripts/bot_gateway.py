"""Local interactive profile editor for the private web host."""
from pathlib import Path
import os,chat_gateway
if __name__=='__main__':
    os.umask(0o077)
    chat_gateway.main(chat_gateway.Gateway(Path.home()/'.orchestra/host/bot-gateway.json'))
