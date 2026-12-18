# TOV4R V1.0 — Checklist de recette

Gel des fonctionnalités. Ne pas réinitialiser les données de production.

- [x] Dernière version avant ce lot: déploiement Railway SUCCESS (18 décembre 2026).
- [x] Suites AutoMod et Server Manager de cette version réussies (incluant AI et Ticket V8).
- [x] Service de production identifié; volume /app/data de 500 MB monté.
- [ ] Suite intégrale des tests sur ce commit de finalisation.
- [ ] Déploiement SUCCESS du commit de finalisation.
- [ ] Connexion gateway et /health confirmées directement dans Discord.
- [ ] Recette en serveur de test: commandes propriétaire, refus non-propriétaire, report/appeal, ticket, voice, notifications et sauvegarde.
- [ ] Dashboard: connexion réelle, lecture du score et enregistrement des réglages sans modification non autorisée.
- [ ] Vérifier sauvegarde cohérente du volume; ne pas confondre backup de structure et backup de la base.
- [ ] Valider disponibilité/veille et budget d'hébergement. La veille est activée dans le service Railway observé.
- [ ] Monitoring externe et alertes hors ligne si nécessaires; aucune configuration externe confirmée.
- [ ] Avant diffusion publique: revue confidentialité, conditions, contact de support et droits de suppression des données.

Rollback: revenir au dernier déploiement connu fonctionnel sans supprimer le volume ni remplacer les secrets. Aucun test destructif sur le serveur de production.
