## LOROTA

### Resumo do jogo

LOROTA se trata de uma versão digital do jogo de cartas conhecido no Brasil como Duvido ou Blefe, o jogo funciona da seguinte forma:  
- O jogo pode ter de 1 a 12 jogadores
- O jogo pode ter de 1 a 6 baralhos franceses
- Cada jogador possui uma determinada quantidade de cartas de baralho francês para jogar e um turno para jogar de uma a quatro cartas
- O jogo pede para que os jogadores joguem um tipo específico de carta
- Mesmo o jogo pedindo um tipo específico de carta, os jogadores podem jogar qualquer tipo de carta
- Após cada jogada, há um tempo de 4.5s onde os outros jogadores podem declarar que duvidam que aquele que jogou tenha, de fato, jogado a carta que foi pedida
- Quando um jogador A duvida de um jogador B, duas coisas podem acontecer;
    - O jogador A está certo e o jogador B recebe todas as cartas da pilha + as cartas jogadas
    - O jogador A está errado e o mesmo recebe todas as cartas da pilha + as cartas jogadas

Para que o jogo chegue ao fim, um dos jogadores precisa ficar sem cartas, assim vencendo o jogo

### Design do jogo

A arte dos botões e das cartas foi feita com o Claude e, por ora, ele não possui efeitos sonoros ou música.  
A UI do jogo se trata de um fundo verde onde é possível ver a quantidade de cartas de outros jogadores, a carta que o jogo pede, a pilha e, no canto inferior, suas cartas. Além disso, você possui um botão para jogar acima das suas cartas e um para sair no canto superior da tela. No momento em que você pode duvidar de outros jogadores, há uma barra para mostrar o tempo passando e os botões de duvidar e de deixar passar (não duvidar)

O jogo foi feito em Pygame devido à experiência dos membros da equipe com Python e Pygame

### Demo do jogo

FIXME [Vídeo do jogo]

O jogo possui duas versões:
- Uma para computadores gerais, que precisam de Python e de Pygame instalado
- Uma para Android, que precisa ser executada no app PyDroid 3 com o Pygame instalado

---
## Equipe

- [Vitor Gabriel "VG" Emidio](https://github.com/Voiidhead)
- [Luiz Heytor "Japão" do Nascimento](https://github.com/NoxHG)
- [Mateus "C?" Lemos](https://github.com/archangello)
- [Claudio](https://claude.ai)
