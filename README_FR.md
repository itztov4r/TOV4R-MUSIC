# TOV4R COMMUNITY — Guide d'exploitation V1.0

Bot communautaire Discord, séparé du service musique. La branche de production est `feature/tov4r-ai-agent`.

## Démarrage et accès

- Sur un nouveau serveur uniquement : `/setup`. Pour un serveur existant, les mises à jour conservent les réglages SQLite; ne relancer le setup que si une reconfiguration est nécessaire.
- Commandes slash et préfixe réservées au propriétaire du serveur. Exceptions publiques: `/profile` et `/rank` (profil personnel, réponse privée), `/report_member` et `/appeal`. Le propriétaire peut consulter les autres profils. Dans un salon public, tout membre admis peut écrire `p` pour publier volontairement son propre profil (XP, rang, messages et temps vocal); délai de 10 secondes entre affichages, sans gain XP. Les commandes `/profile` et `/rank` restent privées. Les boutons communautaires ont leurs propres contrôles.
- Permissions: accorder uniquement les permissions nécessaires. Placez le rôle du bot au-dessus des rôles à modérer. Discord interdit notamment le timeout des administrateurs et du propriétaire. Ne pas donner Administrator au bot par défaut.

## Sécurité et modération

| Commande | Fonction |
| --- | --- |
| /security panel, /security score | État, options, score indicatif (pas un audit complet) |
| /security configure | Profil relaxed/normal/strict; filtres et alertes |
| /security_status | État de la surveillance et option containment anti-nuke |
| /mod_history, /mod_dismiss | Historique et retrait d'un cas automatique |
| /security warn_reset | Annuler les cas automatiques d'un membre |
| /blacklist_add, /blacklist_remove, /blacklist_list | Restriction temporaire de chat, warnings séparés |
| /security quarantine, /security quarantine_release, /security quarantine_list | Timeout manuel temporaire et suivi |
| /security lockdown | Restriction temporaire du chat public (confirmation, 0 pour arrêter) |
| /report_member, /security reports | Signalement privé et revue |
| /appeal, /security appeals | Contester ses propres cas automatiques; revue propriétaire |
| /backup, /backup_list, /backup_restore | Export et restauration des réglages du bot |
| /security restore | Aperçu et recréation de ressources manquantes: salons privés, rôles sans privilèges |
| /health | Connexion, latence, uptime et pic mémoire si disponible |

En mode normal : 6 messages dans 8 secondes, 3 répétitions dans 8 secondes, délai entre avertissements de spam de 5 secondes. Six broadcasts @everyone/@here déclenchent le filtre de mentions; les tags ordinaires ne sont pas interdits. Le propriétaire et les bots sont exemptés d'AutoMod. Avec ban_after_3 activé, trois cas automatiques non annulés en 24h déclenchent la politique: warn, timeout 1 min si possible, puis ban si nouvelle infraction après le timeout. Les raids peuvent avoir une politique distincte. Un retrait de warn n'annule pas un timeout ou ban déjà appliqué. Notifications privées si Discord les permet.

Les alertes de comptes récents, ghost ping et spam vocal ne prouvent pas une faute. Revoir avant sanction. Les filtres d'insultes et le raid-lock sont configurables. Les actions de restauration ne récupèrent ni messages, ni affectations de rôles, ni permissions originales.

## Autres modules

- `/help` : centre des commandes. `/invite` : lien d'installation. 
- Voice temporaire et boutons de contrôle, accueil vocal optionnel.
- Tickets privés, priorité, historique et export de transcription.
- XP, rangs, cosmétiques, événements, suggestions, votes, anniversaires et giveaways.
- `/server scan` et commandes de gestion avec confirmation. AI désactivée par défaut, activation et utilisation soumises aux contrôles de propriétaire.

## Hébergement et données

Python 3.12, `pip install -r requirements.txt`, `python bot.py`. Sur Railway, utiliser le service **Tov4r Bot**, une seule instance et le volume persistant `/app/data`. Ne pas supprimer le volume, réinitialiser les secrets ou utiliser le service musique. Ne jamais publier le token Discord ou DASHBOARD_KEY.

Le dashboard privé utilise une clé administrateur; le wizard OAuth nécessite sa propre configuration. Voir [DASHBOARD_WEB.md](DASHBOARD_WEB.md). Le point `/healthz` renvoie un statut de connexion lorsque le serveur HTTP est accessible. Il ne constitue pas un système autonome d'alertes hors ligne; un moniteur indépendant doit être configuré. Vérifier les conditions et coûts de Railway avant toute modification du mode veille.

Les backups de structure et de paramètres ne sont pas une sauvegarde intégrale du volume SQLite. Les conserver dans un espace privé et effectuer une sauvegarde cohérente du volume avant migration. Les logs AutoMod ne conservent pas le texte des messages, mais les raisons de signalements et transcriptions peuvent contenir des données privées. Restreindre l'accès.

## Tests et validation

`python -m unittest discover -s tests -v`

Consulter [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md). Les tests hors ligne et le statut Railway ne prouvent pas une interaction Discord réelle. Vérifier les commandes, permissions, panels, notifications et connexion sur un serveur de test avant de considérer la recette terminée.
