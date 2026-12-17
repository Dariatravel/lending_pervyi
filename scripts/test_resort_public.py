from datetime import date
from resort_public import published,structured


def test_refresh(tmp_path):
    p=tmp_path/"index.html"
    for amount in (4200,5800):
        p.write_text(f'<section id="prices"><h3>ЦЕНЫ (РАННЕЕ БРОНИРОВАНИЕ 2027):</h3><p>Люкс двухместное размещение</p><li>{amount}₽ - май</li><li>1000₽ - доп место</li></section>Минимум ночей: 3')
        lines,minimum=published(p)
        rates=structured(lines,minimum,date(2026,12,17),"test")
        assert len(rates)==1 and rates[0]["amount"]==amount
        assert rates[0]["min_nights"]==3 and rates[0]["min_guests"]==2
        assert not structured(lines[1:],minimum,date(2026,12,17),"test")
    p.write_text("<section>нет цен</section>")
    assert published(p)==([],1)
