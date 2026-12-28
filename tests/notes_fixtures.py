"""Synthetic trading notes. Every name, number, ticker, code and amount is invented."""


def equity(fills=None, buys="30,00", sells="0,00", fee="-0,01", net="-30,01",
           note_id="1001", when="02/01/2029"):
    fills = fills or [
        "BOVESPA C FRACIONARIO TEST3F ON NM 2 10,00 20,00 D",
        "BOVESPA C VISTA FAKE11 CI @ 1 10,00 10,00 D",
    ]
    return "\n".join([
        "Corretora Ficticia Folha",
        "Número da nota Data Pregão",
        f"Rua Exemplo, 1 {note_id} {when}",
        "Mercado C/V Tipo de Mercado Especificação do Título Observação Quantidade",
        *fills,
        f"Vendas à vista {sells} Valor Líquido das Operações 0,00",
        f"Compras à vista {buys} Taxa de Liquidação {fee}",
        "Taxa de Registro 0,00",
        "Especificações Diversas Emolumentos 0,00",
        "Corretagem 0,00",
        f"Líquido para 04/01/2029 {net}",
    ])


def equity_names(fill="B3 RV LISTADO C VISTA EMPRESA FICTICIA ON NM @ 3 10,00 30,00 D"):
    return "\n".join([
        "NOTA DE CORRETAGEM",
        "Nr. Nota Folha Data pregão",
        "3003 1 05/03/2029",
        "Q Negociação C/V Tipo mercado",
        fill,
        "Vendas à vista 0,00 Valor líquido das operações 30,00 D",
        "Compras à vista 30,00 Taxa de liquidação/CCP 0,01 D",
        "Emolumentos 0,00 D",
        "Líquido para 07/03/2029 30,01 D",
    ])


def treasury(title="Tesouro Teste 2040", wrapped="", total="20,01", side="Compra"):
    return "\n".join([
        "Número do",
        "Nota de Negociação de Títulos",
        "protocolo",
        "4004",
        "Públicos",
        "Mercado Status Tipo Data",
        f"7000 Em Liquidação {side} 02/01/2029",
        "Título Valor 1 título Quantidade Tx BVMF Tx Agente Custódia",
        f"{title} 1000,33 0,02 R$ 0,00 0,00%",
        f"{wrapped}Valor Total",
        total,
        "Consulte o Tesouro Direto.",
    ])


def nu_cdb(operation="VENDA FINAL", command="55 ", gross="50,00", tax="-", net="50,00"):
    tax = tax if tax == "-" else f"R$ {tax}"
    return "\n".join([
        "Número",
        "Nota de Negociação de Títulos",
        "5005-01/2029",
        "Públicos e Privados",
        "Nota de Local Emissor",
        f"{operation} São Paulo BANCO FICTICIO",
        "Comando Data de Operação Data de Liquidação CNPJ Emissor",
        f"{command}02/01/2029 02/01/2029 00.000.000/0001-00",
        "Conta bancária Tipo/Emitente Título Tx. / CUPON % Indexador",
        "- PRIVADO CDB FLU 0.00 % CDI",
        "CDB1TESTE00",
        "% do Indexador Prazo Custódia Emissão Vencimento",
        "111.00 % FINAL CETIP 02/01/2029 02/01/2031",
        "Quantidade/Valor nominal Preço Unitário da Operação Valor da Operação Rendimentos",
        f"50 R$ 1,00 R$ {gross} POS",
        "Imposto de Renda Federal Outros IOF Valor Líquido Especificação/Observação",
        f"{tax} - - R$ {net} LIQUIDAÇÃO: C/C",
    ])


def xp_cdb(operation="COMPRA", gross="55,55", tax="0,00", net="55,55"):
    return "\n".join([
        "Nota de negociação de títulos Tipo Número Operação",
        f"{operation} 6006 02/01/2029",
        "Ativo Taxa de Emissão Vencimento",
        "CDB FICTICIO - JAN/2031 100% CDI 02/01/2031",
        "Emissor Indexador Carência",
        "FICTICIO CDI 02/01/2031",
        "Título Custódia Liquidação Emissão",
        "CDB FLU CDB2TESTE00 CETIP C/C 02/01/2028",
        "Quantidade Preço Unitário Valor Bruto IOF IR Valor líquido",
        f"50 1,11111111 {gross} 0,00 {tax} {net}",
        "Taxa do Negócio",
        "112,5% CDI",
        "XP Investimentos",
    ])


def fund_note(operation="APLICAÇÃO", tax="0,00", net="20,00"):
    return "\n".join([
        "Número",
        "Nota de Negociação de Fundos de",
        "7007",
        "Investimento",
        "Fundo CNPJ Fundo",
        "Fundo Teste Ref DI 00.000.000/0001-00",
        "Nota de Comando Data de Operação",
        f"{operation} 02/01/2029",
        "Quantidade de cotas Valor da Cota",
        "10,00 R$ 2,00000000",
        "Valor da Operação",
        "R$ 20,00",
        "Imposto de Renda Federal Outros IOF Valor Líquido",
        f"R$ {tax} 0 R$ 0,00 R$ {net}",
    ])


def statement(*lines, title="Extrato de Fundos"):
    lines = lines or (
        "02/01/2029 Compra por aplicação R$ 20,00 R$ 0,00 R$ 0,00 R$ 20,00 10.00000",
        "10/01/2029 Resgate R$ 10,00 R$ 0,00 R$ 0,50 R$ 9,50 5.00000000",
        "31/01/2029 Come cotas R$ 1,00 R$ 0,00 R$ 0,00 R$ 1,00 0.50000",
    )
    return "\n".join([
        f"{title} Período: JAN 2029",
        "Classe: FUNDO TESTE REF DI CNPJ: 00.000.000/0001-00",
        "Transações concluídas Saldo no final do período: R$ 9,00",
        *lines,
        "Transações em processamento",
        "31/01/2029 Compra por aplicação R$ 5,00",
    ])


def make_pdf(*pages, bold_twice=False):
    """Return a minimal text PDF. bold_twice draws all text twice, like Nu's older notes."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        None,  # The page tree, filled in below.
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    kids = []
    for page in pages:
        commands = []
        for index, line in enumerate(page.split("\n")):
            for char, escaped in (("\\", "\\\\"), ("(", "\\("), (")", "\\)")):
                line = line.replace(char, escaped)
            draw = f"BT /F1 8 Tf 20 {820 - 14 * index} Td ({line}) Tj ET".encode("cp1252")
            commands += [draw, draw] if bold_twice else [draw]
        stream = b"\n".join(commands)
        kids.append(f"{len(objects) + 1} 0 R")
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources "
            b"<< /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (len(objects) + 2)
        )
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()

    pdf, offsets = b"%PDF-1.4\n", []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (index, body)
    start = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
    return pdf + b"startxref\n%d\n%%%%EOF\n" % start


def caixinha_row(when, invested, income, tax="0.00", iof="0.00"):
    """A row of a Caixinha statement from its inputs, with the totals worked out the way it prints them."""
    invested_cents, income_cents = (round(float(value) * 100) for value in (invested, income))
    gross = invested_cents + income_cents
    net = gross - round(float(tax) * 100) - round(float(iof) * 100)
    values = [invested_cents, income_cents, gross, round(float(tax) * 100), round(float(iof) * 100), net]
    return " ".join([when, *(f"R$ {value / 100:,.2f}" for value in values)])


def caixinha_statement(*rows, start="01/01/2029", end="05/01/2029", name="CAIXA TESTE"):
    """Newest first, as it is printed. The personal data is invented."""
    rows = rows or (
        caixinha_row("05/01/2029", "1234.50", "0.50"),
        caixinha_row("04/01/2029", "1234.50", "0.00"),
        caixinha_row("03/01/2029", "34.50", "0.00"),
    )
    return "\n".join([
        "Extrato de Rendimentos - Caixinha RDB",
        "Dados da conta Nome: PESSOA FICTICIA",
        "CPF: 00000000000",
        "Conta: 0000000-0",
        f"Período do extrato {start} a {end}",
        f"Nome da Caixinha {name}",
        "Data Valor Investido Rendimento Valor Bruto IR IOF Líquido",
        *rows,
        "CNPJ: 00.000.000/0001-00",
        "Em caso de qualquer dúvida, fique à vontade para nos contatar.",
    ])
