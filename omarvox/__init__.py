"""Omarvox: assistente de voz do Omarchy.

Pipeline: gravar -> transcrever (Hex) -> entender (fast-path ou IA) ->
barreira de segurança -> executar. O estado vai para um JSON que o plugin QML
observa para desenhar a ilha e o ícone da barra.
"""
