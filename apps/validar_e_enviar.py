from flask import request, Response
from lxml import etree
import logging
import re
from io import BytesIO
from utils.xml_da_requisicao import obter_xml_da_requisicao
from utils.adicionar_campo import adicionar_campo

def _parse_xml(xml_data):
    """Parse seguro de XML removendo declarações incompatíveis."""
    limpo = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", xml_data, count=1, flags=re.IGNORECASE)
    parser = etree.XMLParser(recover=True)
    return etree.parse(BytesIO(limpo.encode("utf-8")), parser).getroot()

def validar_e_enviar():
    """
    Endpoint OfficeTrack: Validação com Envio Automático (SendEntry).
    
    COMPORTAMENTO:
    1. Se houver qualquer inconsistência ou campo obrigatório faltando:
       - Retorna Value = 0 (Erro) com pop-up nativo detalhando exatamente O QUE não foi validado.
       - Preenche o campo PENDENCIAS_VALIDACAO no formulário com a lista de pendências.
       - NÃO envia <Action>SendEntry</Action>, mantendo o formulário aberto para correção.
       
    2. Se TODOS os dados estiverem 100% corretos:
       - Retorna Value = 1 (Sucesso) com mensagem de aprovação.
       - Inclui <Action>SendEntry</Action>, fazendo o aplicativo OfficeTrack fechar
         e transmitir a tarefa/formulário imediatamente!
    """
    try:
        xml_data = obter_xml_da_requisicao()
        if not xml_data:
            return _resposta_v2(
                sucesso=False,
                mensagem="Não foi possível ler os dados do formulário.",
                short_text="Erro XML",
                pendencias=["Nenhum dado recebido do aplicativo"]
            )

        root = _parse_xml(xml_data)

        # Extrai campos do formulário em formato case-insensitive
        campos = {}
        for f in root.findall(".//Field"):
            fid = (f.findtext("Id") or f.findtext("ID") or "").strip().upper()
            fval = (f.findtext("Value") or "").strip()
            if fid:
                campos[fid] = fval

        # Extrai linhas de tabelas dinâmicas se existirem
        tabelas = {}
        for table in root.findall(".//TableField"):
            tid = (table.findtext("Id") or table.findtext("ID") or "").strip().upper()
            linhas = []
            for row in table.findall(".//Row"):
                row_data = {}
                for f in row.findall(".//Field"):
                    rfid = (f.findtext("Id") or f.findtext("ID") or "").strip().upper()
                    rfval = (f.findtext("Value") or "").strip()
                    if rfid:
                        row_data[rfid] = rfval
                if row_data:
                    linhas.append(row_data)
            tabelas[tid] = linhas

        logging.info(f"[VALIDAR_ENVIAR] Campos recebidos: {list(campos.keys())}")

        # ==============================================================
        # REGRAS DE VALIDAÇÃO (Exemplo real de Atendimento de Campo)
        # ==============================================================
        erros = []

        # 1. Validação de Cliente / Identificação
        cliente = campos.get("CLIENTE") or campos.get("NOME_CLIENTE")
        if not cliente:
            erros.append("• Cliente: Não informado.")

        # 2. Validação de Documento (CPF ou CNPJ) se presente
        doc = campos.get("DOCUMENTO") or campos.get("CPF_CNPJ") or campos.get("CNPJ") or campos.get("CPF")
        if doc:
            numeros = re.sub(r"\D", "", doc)
            if len(numeros) not in (11, 14):
                erros.append(f"• Documento ({doc}): Deve ter 11 dígitos (CPF) ou 14 dígitos (CNPJ).")

        # 3. Validação de Defeito e Serviço Executado
        servico = campos.get("SERVICO_EXECUTADO") or campos.get("SERVICO") or campos.get("RESUMO_SERVICO")
        if not servico:
            erros.append("• Serviço Executado: Campo obrigatório não preenchido.")
        elif len(servico) < 10:
            erros.append("• Serviço Executado: Descrição muito curta (mínimo 10 caracteres).")

        # 4. Validação de Leituras Técnicas / Faixas de Operação
        # Exemplo: Pressão deve estar entre 2.0 e 10.0 bar
        pressao_str = campos.get("PRESSAO") or campos.get("VALOR_PRESSAO")
        if pressao_str:
            try:
                p_val = float(pressao_str.replace(",", "."))
                if p_val < 2.0 or p_val > 10.0:
                    erros.append(f"• Pressão ({p_val} bar): Fora da faixa permitida (2.0 a 10.0 bar).")
            except ValueError:
                erros.append(f"• Pressão ({pressao_str}): Valor numérico inválido.")

        # 5. Validação de Temperatura
        # Exemplo: Temperatura máxima de 65°C
        temp_str = campos.get("TEMPERATURA")
        if temp_str:
            try:
                t_val = float(temp_str.replace(",", "."))
                if t_val > 65.0:
                    erros.append(f"• Temperatura ({t_val}°C): Acima do limite seguro (máx 65°C).")
            except ValueError:
                erros.append(f"• Temperatura ({temp_str}): Valor numérico inválido.")

        # 6. Validação de Tabela de Peças / Itens (se houver tabela no form)
        for tid, rows in tabelas.items():
            if "PECA" in tid or "ITEM" in tid or "MATERIAL" in tid:
                for idx, r in enumerate(rows, 1):
                    qtd_str = r.get("QTD") or r.get("QUANTIDADE") or "0"
                    try:
                        qtd = float(qtd_str.replace(",", "."))
                        if qtd <= 0:
                            erros.append(f"• Tabela {tid} (Linha {idx}): Quantidade deve ser maior que zero.")
                    except ValueError:
                        erros.append(f"• Tabela {tid} (Linha {idx}): Quantidade inválida.")

        # ==============================================================
        # DECISÃO: SUCESSO (SendEntry) OU FALHA (Lista de Pendências)
        # ==============================================================
        if erros:
            # Houve inconsistências: bloqueia envio e detalha o que falta
            msg_pop = "Formulário com Pendências:\n\n" + "\n".join(erros[:6])
            if len(erros) > 6:
                msg_pop += f"\n...e mais {len(erros) - 6} pendência(s)."
            msg_pop += "\n\nCorrija os campos e pressione a lixeira para tentar novamente."

            logging.warning(f"[VALIDAR_ENVIAR] Validação reprovada: {erros}")

            return _resposta_v2(
                sucesso=False,
                mensagem=msg_pop,
                short_text="Pendências",
                long_text="Corrija os erros apontados e toque na lixeira",
                pendencias=erros,
                enviar_form=False
            )

        # Tudo 100% validado: libera envio imediato da OS (SendEntry)!
        msg_sucesso = "✅ Todos os dados foram validados com sucesso!\n\nTransmitindo e finalizando o formulário..."
        logging.info("[VALIDAR_ENVIAR] Validação aprovada! Enviando formulário (SendEntry).")

        return _resposta_v2(
            sucesso=True,
            mensagem=msg_sucesso,
            short_text="Validado",
            long_text="Formulário enviado com sucesso",
            pendencias=[],
            enviar_form=True
        )

    except Exception as e:
        logging.error(f"[VALIDAR_ENVIAR] Erro: {e}", exc_info=True)
        return _resposta_v2(
            sucesso=False,
            mensagem=f"Erro interno de validação: {str(e)}",
            short_text="Erro",
            pendencias=[f"Falha de processamento: {str(e)}"],
            enviar_form=False
        )


def _resposta_v2(sucesso, mensagem, short_text, long_text="", pendencias=None, enviar_form=False):
    """
    Gera XML ResponseV2 UTF-16 compatível com o OfficeTrack.
    Se enviar_form=True, inclui <Action>SendEntry</Action> para transmitir e fechar o formulário.
    """
    nsmap = {
        'xsi': 'http://www.w3.org/2001/XMLSchema-instance',
        'xsd': 'http://www.w3.org/2001/XMLSchema'
    }
    response = etree.Element("ResponseV2", nsmap=nsmap)
    message = etree.SubElement(response, "MessageV2")
    etree.SubElement(message, "Text").text = mensagem

    return_value = etree.SubElement(response, "ReturnValueV2")
    fields = etree.SubElement(return_value, "Fields")

    # Atualiza campos informativos de retorno
    adicionar_campo(fields, "STATUS_VALIDACAO", "VALIDADO" if sucesso else "PENDENTE")
    
    texto_pendencias = "Nenhuma pendência encontrada. Dados 100% conformes." if sucesso else "\n".join(pendencias or [])
    adicionar_campo(fields, "PENDENCIAS_VALIDACAO", texto_pendencias)

    etree.SubElement(return_value, "ShortText").text = short_text
    if long_text:
        etree.SubElement(return_value, "LongText").text = long_text
    etree.SubElement(return_value, "Value").text = "1" if sucesso else "0"

    # TAG CRÍTICA: Envia e fecha o formulário se tudo estiver 100% válido!
    if enviar_form:
        etree.SubElement(return_value, "Action").text = "SendEntry"

    xml_header = '<?xml version="1.0" encoding="utf-16"?>\n'
    xml_body = etree.tostring(response, encoding="utf-16", xml_declaration=False).decode("utf-16")
    return Response((xml_header + xml_body).encode("utf-16"), content_type="application/xml; charset=utf-16")
