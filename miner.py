import os
import time
import requests
import sqlite3
from dotenv import load_dotenv

# --- CONFIGURAÇÃO ---
load_dotenv()
API_KEY = os.getenv("RIOT_API_KEY")

# Regiões
PLATFORM_REGION = "br1"
MATCH_REGION = "americas"
HEADERS = {"X-Riot-Token": API_KEY}

# --- BANCO DE DADOS (SQLite) ---
def conectar_banco():
    conn = sqlite3.connect("dados_lol.db")
    cursor = conn.cursor()
    # Cria a tabela se não existir
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS matchups (
            match_id TEXT PRIMARY KEY,
            winner_champ TEXT,
            loser_champ TEXT,
            patch TEXT,
            data_coleta DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    return conn

def salvar_matchup(conn, dados):
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO matchups (match_id, winner_champ, loser_champ, patch)
            VALUES (?, ?, ?, ?)
        """, (dados['match_id'], dados['winner'], dados['loser'], dados['patch']))
        conn.commit()
        # Retorna True se inseriu, False se já existia (rowcount)
        return cursor.rowcount > 0
    except sqlite3.Error as e:
        print(f"Erro no banco: {e}")
        return False

# --- RATE LIMITER ---
class RateLimiter:
    def __init__(self):
        self.reqs_second = 0
        self.reqs_2min = 0
        self.last_reset_second = time.time()
        self.last_reset_2min = time.time()

    def wait(self):
        current_time = time.time()
        
        if current_time - self.last_reset_second >= 1:
            self.reqs_second = 0
            self.last_reset_second = current_time
            
        if current_time - self.last_reset_2min >= 120:
            self.reqs_2min = 0
            self.last_reset_2min = current_time

        # Travas de segurança (18 reqs/1s e 95 reqs/2m)
        if self.reqs_second >= 18:
            time.sleep(1.1)
            self.reqs_second = 0
            self.last_reset_second = time.time()

        if self.reqs_2min >= 95:
            print("--- [PAUSA] Limite de 2 min. Aguardando recarga... ---")
            time.sleep(121 - (current_time - self.last_reset_2min))
            self.reqs_2min = 0
            self.last_reset_2min = time.time()

        self.reqs_second += 1
        self.reqs_2min += 1

limiter = RateLimiter()

# --- FUNÇÕES DE API ---
def make_request(url):
    limiter.wait()
    try:
        response = requests.get(url, headers=HEADERS)
        if response.status_code == 429:
            print("!!! RATE LIMIT (429). Esperando 10s...")
            time.sleep(10)
            return make_request(url)
        elif response.status_code == 403:
            print("!!! ERRO 403: Verifique sua API KEY !!!")
            exit()
        return response
    except Exception:
        return None

# --- LOOP PRINCIPAL ---
def main():
    print("=== INICIANDO COLETA EM MASSA (SQLite) ===")
    conn = conectar_banco()

    # 1. Pegar a lista COMPLETA de Challengers
    print("\n1. Baixando lista de Challengers...")
    url_league = f"https://{PLATFORM_REGION}.api.riotgames.com/lol/league/v4/challengerleagues/by-queue/RANKED_SOLO_5x5"
    resp = make_request(url_league)
    
    if not resp or resp.status_code != 200:
        print("Erro ao buscar liga.")
        return

    entries = resp.json().get('entries', [])
    print(f"-> Encontrei {len(entries)} jogadores na fila Challenger.")

    # 2. Iterar sobre CADA jogador
    count_players = 0
    total_matchups = 0

    for player in entries:
        count_players += 1
        puuid = player.get('puuid')
        name = player.get('summonerId') # Apenas para log visual, se tiver
        
        if not puuid: continue

        print(f"\n[{count_players}/{len(entries)}] Minerando jogador: {puuid[:10]}...")

        # 3. Buscar partidas desse jogador
        url_matches = f"https://{MATCH_REGION}.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids?start=0&count=10"
        resp = make_request(url_matches)
        
        if not resp or resp.status_code != 200: continue
        
        match_ids = resp.json()

        # 4. Processar cada partida
        for match_id in match_ids:
            # Verifica se já temos essa partida no banco antes de gastar requisição!
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM matchups WHERE match_id = ?", (match_id,))
            if cursor.fetchone():
                print(f"   -> [SKIP] Partida {match_id} já existe no banco.")
                continue

            # Se não existe, baixa os detalhes
            url_detail = f"https://{MATCH_REGION}.api.riotgames.com/lol/match/v5/matches/{match_id}"
            resp = make_request(url_detail)

            if resp and resp.status_code == 200:
                match_data = resp.json()
                info = match_data.get('info', {})
                
                # Apenas SoloQ (420)
                if info.get('queueId') == 420:
                    participants = info.get('participants', [])
                    mids = [p for p in participants if p.get('teamPosition') == 'MIDDLE']

                    if len(mids) == 2:
                        winner = mids[0] if mids[0]['win'] else mids[1]
                        loser = mids[1] if mids[0]['win'] else mids[0]
                        
                        dados = {
                            "match_id": match_id,
                            "winner": winner['championName'],
                            "loser": loser['championName'],
                            "patch": info.get('gameVersion')
                        }
                        
                        if salvar_matchup(conn, dados):
                            print(f"   -> [NOVO] {dados['winner']} vs {dados['loser']} (Salvo)")
                            total_matchups += 1
                    else:
                        # Marca como processada mesmo se não for mid, pra não baixar de novo? 
                        # Por enquanto não, focamos só em salvar dados úteis.
                        pass
    
    print(f"\n=== FIM DO CICLO ===")
    print(f"Total de Matchups salvas nesta sessão: {total_matchups}")
    conn.close()

if __name__ == "__main__":
    main()