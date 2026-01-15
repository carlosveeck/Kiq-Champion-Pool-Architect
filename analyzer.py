import sqlite3
import pandas as pd

# --- CONFIGURAÇÃO ---
DB_NAME = "dados_lol.db"
MINHA_POOL = ['Yasuo', 'Zed']
MINIMO_JOGOS = 1 # Para testes com poucos dados, deixei 1. Com muitos dados, suba para 10.

def carregar_dados_normalizados(conn):
    """
    Transforma a tabela 'winner/loser' em uma visão 'jogador/oponente'.
    Isso duplica os dados para podermos calcular o WR de ambos os lados.
    """
    query = "SELECT winner_champ, loser_champ FROM matchups"
    df_raw = pd.read_sql_query(query, conn)
    
    # Lado A: Vencedores (Ganharam = 1)
    df_a = df_raw.rename(columns={'winner_champ': 'champion', 'loser_champ': 'opponent'})
    df_a['win'] = 1
    
    # Lado B: Perdedores (Ganharam = 0)
    df_b = df_raw.rename(columns={'loser_champ': 'champion', 'winner_champ': 'opponent'})
    df_b['win'] = 0
    
    # Junta tudo num tabelão só
    return pd.concat([df_a, df_b], ignore_index=True)

def calcular_estatisticas(df):
    """Calcula WR e Contagem de Jogos para cada par (Champion vs Opponent)"""
    stats = df.groupby(['champion', 'opponent']).agg(
        win_rate=('win', 'mean'),   # Média de vitórias (0 a 1)
        total_games=('win', 'count') # Total de partidas
    ).reset_index()
    
    # Transforma 0.45 em 45.0
    stats['win_rate'] = stats['win_rate'] * 100
    return stats

def main():
    conn = sqlite3.connect(DB_NAME)
    df_full = carregar_dados_normalizados(conn)
    conn.close()
    
    print(f"=== ANÁLISE PROFUNDA DA POOL: {MINHA_POOL} ===")
    print(f"Total de registros processados: {len(df_full)} (visões de jogo)")
    
    stats_globais = calcular_estatisticas(df_full)
    
    # Filtrar apenas dados relevantes (com mínimo de jogos para não distorcer)
    stats_validas = stats_globais[stats_globais['total_games'] >= MINIMO_JOGOS]

    # --- 1. ANÁLISE INDIVIDUAL ---
    fraquezas_coletivas = set() # Vamos guardar os nomes aqui
    
    for meu_champ in MINHA_POOL:
        print(f"\n>> ANÁLISE DE {meu_champ.upper()}:")
        
        # Filtra onde EU sou o campeão
        meus_matchups = stats_validas[stats_validas['champion'] == meu_champ]
        
        if meus_matchups.empty:
            print("   Sem dados suficientes para este campeão.")
            continue
            
        # Onde eu apanho? (WR < 48%)
        counters = meus_matchups[meus_matchups['win_rate'] < 48].sort_values('win_rate')
        
        if counters.empty:
            print("   Nenhum counter estatístico encontrado na base atual.")
        else:
            print(f"   Sofre contra ({len(counters)} campeões):")
            for _, row in counters.iterrows():
                print(f"    - {row['opponent']}: {row['win_rate']:.1f}% WR ({row['total_games']} jogos)")
                fraquezas_coletivas.add(row['opponent'])

    # --- 2. CRUZAMENTO (INTERSECÇÃO) ---
    print("\n" + "="*40)
    print("=== O BURACO DA POOL (Intersecção) ===")
    
    # Agora precisamos validar: Desses counters todos, quais batem na pool INTEIRA?
    # Uma fraqueza real é quando TODOS os meus bonecos têm WR < 48% contra X.
    
    ameacas_reais = []
    
    if not fraquezas_coletivas:
        print("Sua pool parece segura (ou faltam dados). Nenhuma fraqueza detectada.")
        return

    for inimigo in fraquezas_coletivas:
        # Verifica o WR de CADA um dos meus champs contra esse inimigo
        eh_ameaca_real = True
        detalhes = []
        
        for meu_champ in MINHA_POOL:
            # Busca o WR específico na tabela
            match = stats_validas[
                (stats_validas['champion'] == meu_champ) & 
                (stats_validas['opponent'] == inimigo)
            ]
            
            if match.empty:
                # Se não tem dados contra um dos meus champs, não posso afirmar que é counter comum
                eh_ameaca_real = False 
                break
            
            wr = match.iloc[0]['win_rate']
            if wr >= 49: # Se um dos meus bonecos ganha dele, não é um buraco na pool
                eh_ameaca_real = False
                break
                
            detalhes.append(f"{meu_champ} ({wr:.1f}%)")
        
        if eh_ameaca_real:
            ameacas_reais.append((inimigo, detalhes))

    if not ameacas_reais:
        print("Nenhum campeão countera TODOS os seus bonecos ao mesmo tempo (com os dados atuais).")
        print("Isso é bom! Significa que você sempre tem uma resposta.")
    else:
        print(f"Identificamos {len(ameacas_reais)} ameaças críticas:")
        for ameaca, dets in ameacas_reais:
            print(f" [PERIGO] {ameaca} vence: {', '.join(dets)}")

        # --- 3. SISTEMA DE RECOMENDAÇÃO ---
        print("\n" + "="*40)
        print("=== SUGESTÃO DO ARCHITECT ===")
        print("Buscando campeões que matam suas ameaças...")
        
        # Lista dos nomes das ameaças
        nomes_ameacas = [x[0] for x in ameacas_reais]
        
        # Filtra na base global: Quem ganha dessas ameaças?
        # Queremos: Champion X onde Opponent IN [ameacas] e WR > 52
        candidatos = stats_validas[
            (stats_validas['opponent'].isin(nomes_ameacas)) &
            (stats_validas['win_rate'] > 52)
        ]
        
        # Pontuação: Quantas ameaças ele cobre? E qual a média de WR?
        ranking = candidatos.groupby('champion').agg(
            ameacas_cobertas=('opponent', 'count'),
            media_wr=('win_rate', 'mean')
        ).reset_index()
        
        # Ordena: 1º Quem cobre mais ameaças, 2º Quem tem maior WR
        ranking = ranking.sort_values(['ameacas_cobertas', 'media_wr'], ascending=False)
        
        if ranking.empty:
            print("Nenhum salvador encontrado na base de dados.")
        else:
            top_3 = ranking.head(3)
            for _, row in top_3.iterrows():
                print(f" -> {row['champion']}: Cobre {row['ameacas_cobertas']} ameaça(s) com média de {row['media_wr']:.1f}% WR")

if __name__ == "__main__":
    main()