# app.py
import os
import io
import pandas as pd
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, send_file
import psycopg2
from psycopg2.extras import RealDictCursor
from werkzeug.utils import secure_filename
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
# A secret key é necessária para usar flash messages
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'fA2YbzNqDpKH9LJtX4sVQmEwOr86pIG1U7dcgk0WvxMYZR5BlTnoj3ChuSebAtxK')
# Limita o tamanho do arquivo de upload para 16MB
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

# Configuração do banco de dados PostgreSQL a partir de variáveis de ambiente
db_config = {
    'dbname': os.environ.get('DB_NAME'),
    'user': os.environ.get('DB_USER'),
    'password': os.environ.get('DB_PASSWORD'),
    'host': os.environ.get('DB_HOST', 'localhost'),
    'port': os.environ.get('DB_PORT', 5432),
}

# Configuração de upload
UPLOAD_FOLDER = os.environ.get('UPLOAD_FOLDER', './uploads')
ALLOWED_EXTENSIONS = {'csv', 'xlsx'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER


def allowed_file(filename):
    """
    Verifica se a extensão do arquivo é permitida.
    """
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def get_db_connection():
    """
    Cria e retorna uma conexão com o banco de dados usando psycopg2.
    """
    conn = psycopg2.connect(
        dbname=db_config['dbname'],
        user=db_config['user'],
        password=db_config['password'],
        host=db_config['host'],
        port=db_config['port'],
        cursor_factory=RealDictCursor
    )
    return conn

@app.context_processor
def inject_nav():
    """
    Injeta itens de navegação em todas as views.
    """
    nav_items = [
        {'endpoint': 'index', 'title': 'Home'},
        {'endpoint': 'orcamentacao', 'title': 'Orçamentação'},
        {'endpoint': 'upload_realizado', 'title': 'Upload'}
    ]
    return dict(nav_items=nav_items)

@app.route('/')
def index():
    """
    Rota raiz que busca dados de métricas e gráfico para o dashboard do banco de dados.
    """
    # Ano atual e mês para cálculo de métricas
    year = datetime.today().year
    current_month = datetime.today().month

    conn = get_db_connection()
    cur = conn.cursor()

    # Busca todos os lançamentos para o ano com a informação de tipo (receita/despesa)
    cur.execute(
        """
        SELECT l.mes, l.valor_previsto, l.valor_realizado, t.nome AS tipo
        FROM lancamento l
        JOIN linha_orcamentaria lo ON l.linha_id = lo.id
        JOIN subgrupo sg ON lo.subgrupo_id = sg.id
        JOIN grupo g ON sg.grupo_id = g.id
        JOIN tipo t ON g.tipo_id = t.id
        WHERE l.ano = %s
        """,
        (year,)
    )
    rows = cur.fetchall()

    cur.close()
    conn.close()

    # Inicializa variáveis para o cálculo
    labels = ['Jan','Fev','Mar','Abr','Mai','Jun','Jul','Ago','Set','Out','Nov','Dez']
    previsto_data = [0] * 12
    realizado_data = [0] * 12
    
    realized_sum = 0
    future_previsto_sum = 0
    
    realized_receita = 0
    realized_despesa = 0
    future_receita = 0
    future_despesa = 0

    # Itera sobre os dados para popular os arrays do gráfico e calcular as somas
    for row in rows:
        mes = row['mes']
        vp = float(row['valor_previsto']) if row['valor_previsto'] is not None else 0
        vr = float(row['valor_realizado']) if row['valor_realizado'] is not None else 0
        tipo = row['tipo'].lower()

        idx = mes - 1
        previsto_data[idx] += vp
        realizado_data[idx] += vr

        if mes <= current_month:
            realized_sum += vr
            if tipo == 'receita':
                realized_receita += vr
            else:
                realized_despesa += vr
        else:
            future_previsto_sum += vp
            if tipo == 'receita':
                future_receita += vp
            else:
                future_despesa += vp

    # Calcula as métricas principais
    eac_value = realized_sum + future_previsto_sum
    etc_value = future_previsto_sum

    # Função para calcular o percentual de lucro
    def calc_pct_lucro(receita, despesa):
        lucro = receita - despesa
        return round((lucro / receita) * 100, 2) if receita > 0 else 0

    metrics = {
        'Realizado': {
            'value': realized_sum,
            'percentage': calc_pct_lucro(realized_receita, realized_despesa)
        },
        'EAC': {
            'value': eac_value,
            'percentage': calc_pct_lucro(realized_receita + future_receita, realized_despesa + future_despesa)
        },
        'ETC': {
            'value': etc_value,
            'percentage': calc_pct_lucro(future_receita, future_despesa)
        }
    }
    
    return render_template(
        'index.html',
        metrics=metrics,
        labels=labels,
        previsto=previsto_data,
        realizado=realizado_data
    )

@app.route('/orcamentacao')
def orcamentacao():
    """
    Rota que busca linhas orçamentárias e lançamentos para um ano específico.
    """
    year = request.args.get('year', datetime.today().year, type=int)
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, codigo, nome AS descricao 
        FROM linha_orcamentaria;
        """
    )
    linhas = cur.fetchall()

    cur.execute(
        """
        SELECT id, linha_id, mes, valor_previsto, valor_realizado 
        FROM lancamento 
        WHERE ano = %s;
        """,
        (year,)
    )
    lancamentos = cur.fetchall()
    cur.close()
    conn.close()

    return render_template(
        'orcamentacao_previsao.html',
        linhas=linhas,
        lancamentos=lancamentos,
        year=year
    )
    
@app.route('/download_template')
def download_template():
    """
    Gera e faz o download de um template CSV.
    """
    # Cria dados de exemplo para o template
    data = {'codigo': ['001', '002', '003'], 'mes': ['1', '2', '3'], 'valor_realizado': [1000, 2000, 1500], 'ano': [2025, 2025, 2025]}
    df = pd.DataFrame(data)
    
    # Salva o DataFrame em um objeto de arquivo temporário
    output = io.StringIO()
    df.to_csv(output, index=False)
    output.seek(0)
    
    # Envia o arquivo para o usuário
    return send_file(io.BytesIO(output.getvalue().encode('utf-8')),
                     mimetype='text/csv',
                     as_attachment=True,
                     download_name='template_realizado.csv')

@app.route('/upload_realizado', methods=['GET', 'POST'])
def upload_realizado():
    """
    Rota para download e upload de template de lançamentos realizados.
    GET: exibe a página com botões.
    POST: processa o arquivo enviado e importa dados.
    """
    if request.method == 'POST':
        if 'file' not in request.files:
            flash('Nenhum arquivo selecionado.', 'error')
            return redirect(url_for('upload_realizado'))
        file = request.files['file']
        if file.filename == '':
            flash('Nenhum arquivo selecionado.', 'error')
            return redirect(url_for('upload_realizado'))

        if file and allowed_file(file.filename):
            try:
                # Leitura do arquivo direto do stream
                if file.filename.lower().endswith('.csv'):
                    df = pd.read_csv(io.StringIO(file.read().decode('utf-8')))
                else: # Assume .xlsx
                    df = pd.read_excel(io.BytesIO(file.read()))
            except Exception as e:
                flash(f'Erro ao ler o arquivo: {e}', 'error')
                return redirect(url_for('upload_realizado'))

            # Validação de colunas obrigatórias
            required_cols = ['codigo', 'mes', 'ano', 'valor_realizado']
            missing_cols = [col for col in required_cols if col not in df.columns]
            if missing_cols:
                flash(f"Arquivo inválido: colunas faltando: {', '.join(missing_cols)}.", 'error')
                return redirect(url_for('upload_realizado'))

            conn = get_db_connection()
            cur = conn.cursor()
            errors = []

            for idx, row in df.iterrows():
                try:
                    codigo = str(row['codigo']).strip()
                    mes = int(row['mes'])
                    ano = int(row['ano'])
                    valor = float(row['valor_realizado'])

                    # Obter id da linha_orcamentaria
                    cur.execute(
                        'SELECT id FROM linha_orcamentaria WHERE codigo = %s', (codigo,)
                    )
                    result = cur.fetchone()
                    if not result:
                        errors.append(f"Linha orçamentária não encontrada para código {codigo} (linha {idx + 2}).")
                        continue
                    linha_id = result['id']

                    # Atualizar ou inserir lançamento
                    cur.execute(
                        'UPDATE lancamento SET valor_realizado = %s WHERE linha_id = %s AND mes = %s AND ano = %s',
                        (valor, linha_id, mes, ano)
                    )
                    if cur.rowcount == 0:
                        # Se não atualizou, significa que o lançamento não existe, então insere
                        cur.execute(
                            'INSERT INTO lancamento (linha_id, mes, ano, valor_realizado) VALUES (%s, %s, %s, %s)',
                            (linha_id, mes, ano, valor)
                        )
                except Exception as e:
                    errors.append(f"Erro ao processar a linha {idx + 2}: {e}")
                    conn.rollback() # Desfaz as alterações se houver erro
                    cur.close()
                    conn.close()
                    flash(f"Ocorreu um erro inesperado. As alterações foram desfeitas. Erro: {errors[-1]}", 'error')
                    return redirect(url_for('upload_realizado'))

            conn.commit()
            cur.close()
            conn.close()

            if errors:
                for err in errors:
                    flash(err, 'error')
                flash('Importação concluída com erros.', 'warning')
            else:
                flash('Importação concluída com sucesso!', 'success')
            return redirect(url_for('upload_realizado'))
        else:
            flash('Tipo de arquivo não permitido.', 'error')
            return redirect(url_for('upload_realizado'))

    # Método GET
    return render_template('upload_realizado.html')

if __name__ == '__main__':
    # Garante pasta de uploads
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    app.run(debug=True)
