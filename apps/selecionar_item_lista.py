from flask import request, Response
from lxml import etree
import logging
import re
from io import BytesIO
from utils.xml_da_requisicao import obter_xml_da_requisicao
from utils.gerar_erro import gerar_erro_xml

# Catálogo mock de itens/produtos técnicos para seleção
CATALOGO_EXEMPLO = [
    {
        "categoria": "CLIMATIZACAO",
        "itens": [
            {"value": "AC-SPLIT-12K", "text": "Ar Condicionado Split Hi-Wall 12.000 BTU Inverter"},
            {"value": "AC-SPLIT-18K", "text": "Ar Condicionado Split Hi-Wall 18.000 BTU Inverter"},
            {"value": "COMP-ROT-12K", "text": "Compressor Rotativo R410A 12.000 BTU"},
            {"value": "FILT-AR-G4", "text": "Filtro de Ar Descartável G4 (Plissado)"},
            {"value": "GAS-R410A", "text": "Fluido Refrigerante R410A (Carga Kg)"},
        ]
    },
    {
        "categoria": "ELETRICA",
        "itens": [
            {"value": "DISJ-BIP-20A", "text": "Disjuntor Bipolar Din 20A Curva C"},
            {"value": "DISJ-TRIP-32A", "text": "Disjuntor Tripolar Din 32A Curva C"},
            {"value": "CONT-3P-25A", "text": "Contator Tripolar 25A Bobina 220V"},
            {"value": "RELE-TERM-16A", "text": "Relé Térmico de Sobrecarga 12-18A"},
            {"value": "CABO-FLEX-4MM", "text": "Cabo Flexível 4.0mm² 750V (Metro)"},
        ]
    },
    {
        "categoria": "HIDRAULICA",
        "itens": [
            {"value": "VALV-ESF-34", "text": "Válvula de Esfera Latão 3/4\" Passagem Plena"},
            {"value": "BOMB-AUTO-1CV", "text": "Bomba Centrífuga Autoaspirante 1.0 CV"},
            {"value": "PRESSOSTATO-AGUA", "text": "Pressostato para Bomba de Água 20-40 PSI"},
            {"value": "FILT-Y-1POL", "text": "Filtro Tipo Y Bronze 1\" Rosca BSP"},
        ]
    },
    {
        "categoria": "SERVICOS",
        "itens": [
            {"value": "SERV-PREV", "text": "Manutenção Preventiva Padrão com Checklist"},
            {"value": "SERV-CORR", "text": "Manutenção Corretiva Emergencial / Reparo"},
            {"value": "SERV-HIGIENIZ", "text": "Higienização Química Completa e Assepsia"},
            {"value": "SERV-CALIBRAC", "text": "Calibração e Teste de Estanqueidade"},
            {"value": "SERV-LAUDO", "text": "Emissão de Laudo Técnico e ART"},
        ]
    }
]

def _parse_xml(xml_data):
    """Parse seguro de XML removendo declarações incompatíveis."""
    limpo = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", xml_data, count=1, flags=re.IGNORECASE)
    parser = etree.XMLParser(recover=True)
    return etree.parse(BytesIO(limpo.encode("utf-8")), parser).getroot()

def selecionar_item_lista():
    """
    Endpoint OfficeTrack: Modalidade Value Selection (Lista de Itens / Popup)
    
    Recebe os campos do formulário (opcionalmente CATEGORIA ou FILTRO)
    e retorna o XML <Response><ReturnValue><Items><Item>...</Item></Items></ReturnValue></Response>
    
    No OfficeTrack, o controle Web Service configurado como "Value Selection"
    abre um pop-up nativo com a lista de itens. Quando o operador seleciona um,
    o valor escolhido é gravado no próprio campo do formulário!
    """
    try:
        xml_data = obter_xml_da_requisicao()
        categoria_filtro = ""
        termo_busca = ""

        if xml_data:
            try:
                root = _parse_xml(xml_data)
                for f in root.findall(".//Field"):
                    fid = (f.findtext("Id") or f.findtext("ID") or "").strip().upper()
                    fval = (f.findtext("Value") or "").strip()
                    if fid in ("CATEGORIA", "TIPO", "SETOR", "GRUPO"):
                        categoria_filtro = fval.upper()
                    elif fid in ("BUSCA", "PESQUISA", "FILTRO", "ITEM_BUSCA"):
                        termo_busca = fval.upper()
            except Exception as ex:
                logging.warning(f"[LISTA_WS] Aviso no parse do XML de entrada: {ex}")

        logging.info(f"[LISTA_WS] Categoria filtro: '{categoria_filtro}', Busca: '{termo_busca}'")

        # Seleciona os itens com base no filtro ou lista completa
        itens_filtrados = []
        for grupo in CATALOGO_EXEMPLO:
            if categoria_filtro and categoria_filtro not in grupo["categoria"] and grupo["categoria"] not in categoria_filtro:
                continue
            for item in grupo["itens"]:
                if termo_busca:
                    if termo_busca in item["text"].upper() or termo_busca in item["value"].upper():
                        itens_filtrados.append(item)
                else:
                    itens_filtrados.append(item)

        # Se nenhum bateu no filtro, retorna todos para nunca deixar a lista vazia
        if not itens_filtrados:
            for grupo in CATALOGO_EXEMPLO:
                itens_filtrados.extend(grupo["itens"])

        # Monta a estrutura oficial de Value Selection do OfficeTrack
        # <Response>
        #   <ReturnValue>
        #     <Items>
        #       <Item>
        #         <Text>Nome Amigável</Text>
        #         <Value>CODIGO</Value>
        #       </Item>
        #     </Items>
        #   </ReturnValue>
        # </Response>
        response = etree.Element("Response")
        return_value = etree.SubElement(response, "ReturnValue")
        items_node = etree.SubElement(return_value, "Items")

        for it in itens_filtrados:
            item_node = etree.SubElement(items_node, "Item")
            etree.SubElement(item_node, "Text").text = it["text"]
            etree.SubElement(item_node, "Value").text = it["value"]

        xml_declaration = '<?xml version="1.0" encoding="utf-8"?>\n'
        xml_str = etree.tostring(response, encoding="utf-8", xml_declaration=False).decode("utf-8")
        resposta_final = xml_declaration + xml_str

        logging.debug(f"[LISTA_WS] Resposta gerada com {len(itens_filtrados)} itens: {resposta_final[:200]}...")

        return Response(resposta_final, mimetype="application/xml; charset=utf-8")

    except Exception as e:
        logging.error(f"[LISTA_WS] Erro ao gerar lista: {e}", exc_info=True)
        return gerar_erro_xml(f"Erro ao carregar lista: {str(e)}", "Erro Lista")
