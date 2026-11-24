# Mémoire et assistant

*Étude de faisabilité de [`memoire.md`](../specs/memoire.md). Cas : A3, B1, E4, I1, I2, I3, K5, K6, L6, A1.*

## Stockage

- SQLite est dans la bibliothèque standard de Python ; la recherche plein texte FTS5 est incluse dans les versions
  courantes ; `VACUUM` réécrit le fichier après effacement. Volume : 50 000 événements de 4 Kio au plus = < 200 Mo, en
  pratique bien moins. **F**.
- Une mémoire **par robot** est nécessaire (la naissance se joue une fois par robot) : PyCozmo reçoit le numéro de
  série du robot à la connexion (`Client.serial_number`, vérifié dans le code). **F**.

## Lecture par un assistant

- Le serveur MCP de lecture ouvre le fichier en lecture seule (`mode=ro`) dans un autre processus ; SQLite gère un
  écrivain et des lecteurs concurrents (mode WAL). **F**.
- Cozmonaute utilise des assistants en ligne de commande (Claude, Codex) ou une API, distante ou locale : ce que
  l'assistant lit peut quitter la machine. D'où le masquage des noms par défaut et la nature de chaque fait dans les
  réponses. **F**.
- La **réflexion** d'un assistant sur la mémoire (inspirée des Generative Agents, monde simulé) n'est qu'une
  proposition, acceptée ou non par la personne : **F**, à l'étape 9.

## Absence et vacances

- Restaurer humeurs et besoins avec le temps écoulé, plafonné ; mode vacances qui fige : simple arithmétique de dates.
  **F**.

## Sources

- [SQLite FTS5](https://www.sqlite.org/fts5.html) ; [SQLite WAL](https://www.sqlite.org/wal.html).
- [Generative Agents](https://arxiv.org/abs/2304.03442).
