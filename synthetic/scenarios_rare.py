"""More programs for the three classes that hardly occur in the real cohorts (label round 3).

Same format and rules as ``synthetic.scenarios``: written from the codebook and general knowledge
of introductory courses, with no student's code. The names of the states say what they are.
"""

from __future__ import annotations

from synthetic.program import P

MUT = [
    P(
        "mutable_default",
        """
def register(student, course, <X>:
    <Y>
    print(course, "has", len($lst), "students")
    return $lst

maths = register("$who", "Maths")
physics = register("Tom", "Physics"<Z>)
print(maths)
print(physics)
""",
        {
            "blank": ("$lst)", "pass"),
            "bad": ("$lst=[])", "$lst.append(student)"),
            "bad2": ("$lst=[])", "$lst += [student]"),
            "look": ("$lst=[])", 'print("start:", $lst)\n    $lst.append(student)'),
            "wrong": ("$lst=[])", "$lst.append(student)", ", []"),
            "wrong2": ("$lst=list())", "$lst.append(student)\n    student = []"),
            "good": ("$lst=None)", "$lst = ($lst or []) + [student]"),
        },
        lst=["students", "group", "members", "roll"],
        who=["Ann", "Lee", "Maya"],
    ),
    P(
        "mutable_default",
        """
def splitDigits($n, <X>:
    while $n > 0:
        <Y>
        $n = $n // 10
    return digits

print(splitDigits($a))
print(splitDigits($b))
""",
        {
            "blank": ("digits)", "pass"),
            "bad": ("digits=[])", "digits.append($n % 10)"),
            "bad2": ("digits=[])", "digits.insert(0, $n % 10)"),
            "look": ("digits=[])", "print(digits)\n        digits.append($n % 10)"),
            "wrong": ("digits=[0])", "digits.append($n % 10)"),
            "good": ("digits=())", "digits = digits + ($n % 10,)"),
        },
        n=["n", "num", "number"],
        a=["472", "3051"],
        b=["86", "19"],
    ),
    P(
        "mutable_default",
        """
class Cart:
    def __init__(self, owner, <X>:
        self.owner = owner
        self.items = <Y>

    def add(self, item):
        self.items.append(item)

first = Cart("$who")
second = Cart("Sam")
first.add("$thing")
print(first.items)
print(second.items)
""",
        {
            "blank": ("size)", "[]"),
            "bad": ("items=[])", "items"),
            "bad2": ("items=list())", "items"),
            "wrong": ("items=[])", "(items)"),
            "look": ("items=[])", "items\n        print(owner, items)"),
            "good": ("items=None)", "items or []"),
            "good2": ("items=())", "list(items)"),
        },
        who=["Ann", "Kim"],
        thing=["milk", "book", "pen"],
    ),
    P(
        "mutable_default",
        """
def addMark(name, mark, <X>:
    <Y>
    return book

classA = addMark("$who", $m)
classB = addMark("Omar", 71)
print("A:", classA)
print("B:", classB)
""",
        {
            "blank": ("book)", "book = {name: mark}"),
            "bad": ("book={})", "book[name] = mark"),
            "bad2": ("book=dict())", "book.update({name: mark})"),
            "look": ("book={})", "book[name] = mark\n    print(len(book), book)"),
            "wrong": ("book={})", "book[name] = mark\n    mark = 0"),
            "good": ("book=None)", "book = dict(book or {})\n    book[name] = mark"),
        },
        who=["Ann", "Lee", "Priya"],
        m=["64", "88", "92"],
    ),
    P(
        "mutable_default",
        """
def uniqueWords(sentence, <X>:
    for word in sentence.split():
        <Y>
    return len(seen)

print(uniqueWords("the cat and the $a"))
print(uniqueWords("a $b"))
""",
        {
            "blank": ("seen)", "pass"),
            "bad": ("seen=set())", "seen.add(word)"),
            "bad2": ("seen=[])", "if word not in seen:\n            seen.append(word)"),
            "look": ("seen=set())", "seen.add(word)\n        print(seen)"),
            "wrong": ("seen=set([]))", "seen.add(word.lower())"),
            "good": ("seen=())", "seen = set(seen) | {word}"),
        },
        a=["dog", "hat", "bird"],
        b=["red car", "tree"],
    ),
]

ALIAS = [
    P(
        "aliasing",
        """
def showBoard(b):
    for row in b:
        print(row)

board = ["-", "-", "-"]
<X>
<Y>
showBoard(board)
print("before the move:", old)
""",
        {
            "blank": ("old = []", "pass"),
            "bad": ("old = board", 'board[$z] = "X"'),
            "bad2": ("old = board", 'board.insert($z, "X")'),
            "look": ("old = board\nprint(old, board)", 'board[$z] = "X"'),
            "wrong": ("old = (board)", 'board[$z] = "X"'),
            "wrong2": ("old = board\nold = old", 'board[$z] = "X"'),
            "good": ("old = list(board)", 'board[$z] = "X"'),
            "good2": ("old = board[:]", 'board[$z] = "X"'),
        },
        z=["0", "1", "2"],
    ),
    P(
        "aliasing",
        """
$lst = [$a, 45, 12, 60]
<X>
<Y>
print("In order:", ordered)
print("As entered:", $lst)
print("First entered:", $lst[0])
""",
        {
            "blank": ("ordered = []", "pass"),
            "bad": ("ordered = $lst", "ordered.sort()"),
            "bad2": ("ordered = $lst", "ordered.reverse()"),
            "look": ("ordered = $lst", "ordered.sort()\nprint($lst)"),
            "wrong": ("ordered = $lst\n$lst = ordered", "ordered.sort()"),
            "good": ("ordered = sorted($lst)", "ordered.reverse()"),
            "good2": ("ordered = $lst.copy()", "ordered.sort()"),
        },
        lst=["marks", "times", "values", "temps"],
        a=["70", "33", "51"],
    ),
    P(
        "aliasing",
        """
def removeSmall(limit):
    numbers = [4, 18, 7, $a, 2]
    <X>
    for n in [4, 7, 2]:
        if n < limit:
            <Y>
    print("all numbers:", numbers)
    print("kept:", kept)

removeSmall($l)
""",
        {
            "blank": ("kept = []", "pass"),
            "bad": ("kept = numbers", "kept.remove(n)"),
            "look": ("kept = numbers", "kept.remove(n)\n            print(numbers)"),
            "wrong": ("kept = (numbers)", "kept.remove(n)"),
            "wrong2": ("kept = numbers\n    numbers = kept", "kept.remove(n)"),
            "good": ("kept = numbers[:]", "kept.remove(n)"),
            "good2": ("kept = list(numbers)", "kept.remove(n)"),
        },
        a=["25", "31"],
        l=["10", "5"],
    ),
    P(
        "aliasing",
        """
monday = ["$a", "maths"]
<X>
<Y>
print("Monday:", monday)
print("Tuesday:", tuesday)
""",
        {
            "blank": ("tuesday = []", "pass"),
            "bad": ("tuesday = monday", 'tuesday.append("$b")'),
            "bad2": ("tuesday = monday", 'tuesday += ["$b"]'),
            "look": ("tuesday = monday\nprint(tuesday)", 'tuesday.append("$b")'),
            "wrong": ("monday = tuesday = monday", 'tuesday.append("$b")'),
            "wrong2": ("tuesday = monday", 'tuesday[1] = "$b"'),
            "good": ("tuesday = monday + []", 'tuesday.append("$b")'),
            "good2": ("tuesday = monday.copy()", 'tuesday.append("$b")'),
        },
        a=["art", "music", "history"],
        b=["sport", "biology"],
    ),
    P(
        "aliasing",
        """
stock = {"apple": $a, "pear": 4}
<X>
for fruit in ["apple", "pear"]:
    <Y>
print("sold today:", stock["apple"] - left["apple"])
print(stock, left)
""",
        {
            "blank": ("left = {'apple': 0}", "pass"),
            "bad": ("left = stock", "left[fruit] = left[fruit] - 1"),
            "look": ("left = stock", "left[fruit] = left[fruit] - 1\n    print(stock)"),
            "wrong": ("left = (stock)", "left[fruit] = left[fruit] - 1"),
            "bad2": ("left = stock", "left.update({fruit: 1})"),
            "good": ("left = dict(stock)", "left[fruit] = left[fruit] - 1"),
            "good2": ("left = stock.copy()", "left[fruit] = left[fruit] - 1"),
        },
        a=["9", "12", "20"],
    ),
    P(
        "aliasing",
        """
import random

deck = list(range(1, $n))
<X>
<Y>
print("top card was", original[0])
print("top card is", deck[0])
print(original == deck)
""",
        {
            "blank": ("original = [0]", "pass"),
            "bad": ("original = deck", "deck.reverse()"),
            "bad2": ("original = deck", "deck.append(deck.pop(0))"),
            "look": ("original = deck\nprint(original[0])", "deck.reverse()"),
            "wrong": ("original = (deck)", "deck.reverse()"),
            "good": ("original = deck[:]", "deck.reverse()"),
            "good2": ("original = list(deck)", "deck.append(deck.pop(0))"),
        },
        n=["11", "53", "14"],
    ),
]

IDENT = [
    P(
        "identity_literal",
        """
def countWord(text, word):
    $c = 0
    for w in text.lower().split():
        if w == word:
            $c += 1
    return $c

times = countWord("$t " * 300, "$t")
if <X>:
    print("exactly three hundred")
else:
    print("not three hundred:", times)
""",
        {
            "blank": "times",
            "bad": "times is 300",
            "bad2": "(times) is 300",
            "wrong": "int(times) is 300",
            "wrong2": "times is not 300",
            "good": "times == 300",
        },
        c=["count", "hits", "total"],
        t=["hello", "python", "yes"],
    ),
    P(
        "identity_literal",
        """
moves = ["ro" + "ck", "paper", "scissors"]
player = "".join(["$a", "$b"])
computer = moves[$k]
if <X>:
    print("You chose rock")
elif player == computer:
    print("Tie")
else:
    print("You chose", player)
""",
        {
            "blank": "False",
            "bad": 'player is "rock"',
            "bad2": 'player.strip() is "rock"',
            "wrong": 'player is str("rock") or player is "rock"',
            "wrong2": 'player is not "paper"',
            "good": 'player == "rock"',
        },
        a=["ro"],
        b=["ck"],
        k=["0", "1", "2"],
    ),
    P(
        "identity_literal",
        """
balance = $a
for month in range(1, 13):
    balance = balance + 50.0
    if <X>:
        print("goal reached in month", month)
print("balance:", balance)
""",
        {
            "blank": "month == 12",
            "bad": "balance is $g",
            "bad2": "balance is $g and month > 0",
            "wrong": "float(balance) is $g",
            "wrong2": "balance is not $g",
            "good": "balance == $g",
            "good2": "balance >= $g",
        },
        a=["100.0", "200.0"],
        g=["400.0", "500.0"],
    ),
]
