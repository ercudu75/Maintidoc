"""Readable schematic shared by the teaching notebook and the combined report."""
def draw_workflow():
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
    fig, ax = plt.subplots(figsize=(9, 4.5))
    fig.patch.set_facecolor('white')
    ax.set(xlim=(0, 1), ylim=(0, 1)); ax.axis('off')
    navy, teal, pale = '#17334b', '#087f8c', '#eef5f7'
    def box(x, y, text, width=.115, color=pale):
        ax.add_patch(FancyBboxPatch((x-width/2,y-.075),width,.15,boxstyle='round,pad=0.008',facecolor=color,edgecolor=teal,lw=1.3))
        ax.text(x,y,text,ha='center',va='center',fontsize=10.5,color=navy)
    def arrow(a,b,color=teal):
        ax.add_patch(FancyArrowPatch(a,b,arrowstyle='-|>',mutation_scale=12,color=color,lw=1.3))
    labels = ['Valider\nle contexte','Choisir\nle parcours','Rechercher\nles preuves','Examiner\nles preuves','Générer\nla réponse','Vérifier\nles sources','Terminer']
    xs = [.07+i*.143 for i in range(7)]
    for x,label in zip(xs,labels): box(x,.72,label)
    for a,b in zip(xs,xs[1:]): arrow((a+.063,.72),(b-.063,.72))
    box(.28,.30,'Demander\nune précision',.17)
    box(.52,.30,'Attendre et\nsauvegarder',.17)
    arrow((.37,.30),(.425,.30))
    arrow((xs[0],.63),(.25,.39))
    arrow((xs[3],.63),(.31,.39))
    arrow((.52,.39),(.52,.49));arrow((.52,.49),(.07,.49));arrow((.07,.49),(.07,.63))
    ax.text(.33,.17,'Reprise : contexte et recherche revérifiés',ha='center',fontsize=8.5,color=navy)
    box(.81,.30,'Outils futurs :\nindisponibles',.21,'#fff3df')
    arrow((xs[1],.63),(xs[1],.56));arrow((xs[1],.56),(.81,.56));arrow((.81,.56),(.81,.39))
    ax.text(.5,.08,'À chaque étape : budget, annulation et échec typé.\nSchéma de lecture ; graphe exact exporté séparément.',ha='center',fontsize=10,color=navy)
    fig.tight_layout(pad=1)
    return fig
