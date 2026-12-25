"""CS1 programs with one place where a misconception can sit (fine-tune v2).

Written for this project from the codebook (Appendix A) and general knowledge of introductory
courses. No student's code is copied. ``synthetic.sessions`` lets a simulated student work on them.

A program has markers ``<X>``, ``<Y>`` ... whose text is given by a *state*. ``states`` maps a
state's name to the markers' text. The names say what the state is:

- ``blank``: before the student writes the part;
- ``bad*``: the pattern that the detector looks for;
- ``wrong*``: a change that still shows the wrong model (it may fail in another way);
- ``good*``: correct;
- ``look*``: the bad code with something added to look at the result.

``$name`` stands for a name or number that is drawn for every session.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Program:
    detector: str
    source: str
    states: dict[str, dict[str, str]]
    names: dict[str, list[str]]
    never: bool = False  # the detector is wrong here: always NONE


def P(detector, source, states, never=False, **names):  # noqa: N802
    keys = [k for k in ("X", "Y", "Z") if f"<{k}>" in source]
    full = {
        s: dict(zip(keys, (v if isinstance(v, tuple) else (v,)) + ("",) * 3, strict=False))
        for s, v in states.items()
    }
    return Program(detector, source.strip("\n") + "\n", full, names, never)


N = ["n", "num", "number", "value", "x"]
ACC = ["total", "summ", "factorSum", "s", "running", "divisors"]
I = ["i", "j", "k", "d", "factor"]  # noqa: E741
LST = ["nums", "scores", "data", "items", "temps", "grades"]

INT = [
    P(
        "int_division",
        """
for $n in range(2, $lim):
    $acc = 0
    for $i in <X>:
        if $n % $i == 0:
            $acc += $i
    if $acc == $n:
        print($n, "is perfect")
""",
        {
            "blank": "",
            "bad": "range(1, $n / 2 + 1)",
            "bad2": "range(1, ($n / 2) + 1)",
            "wrong": "range(1, int($n) / 2 + 1)",
            "wrong2": "range(1, round($n / 2, 1) + 1)",
            "good": "range(1, $n // 2 + 1)",
            "good2": "range(1, int($n / 2) + 1)",
            "good3": "range(1, $n)",
        },
        n=N,
        acc=ACC,
        i=I,
        lim=["500", "1000", "700"],
    ),
    P(
        "int_division",
        """
def median($lst):
    $lst = sorted($lst)
    return <X>

print(median([$a, 4, 19, 7, 12]))
""",
        {
            "blank": "",
            "bad": "$lst[len($lst) / 2]",
            "bad2": "$lst[(len($lst) - 1) / 2]",
            "wrong": "$lst[float(len($lst) / 2)]",
            "wrong2": "$lst[int(len($lst)) / 2]",
            "good": "$lst[len($lst) // 2]",
            "good2": "$lst[int(len($lst) / 2)]",
        },
        lst=LST,
        a=["3", "10", "55"],
    ),
    P(
        "int_division",
        """
width = $w
for row in range(1, 6):
    print(<X> + "*" * row)
print("done")
""",
        {
            "blank": '""',
            "bad": '" " * (width / 2)',
            "bad2": '" " * ((width - row) / 2)',
            "wrong": '" " * float(width / 2)',
            "good": '" " * (width // 2)',
            "good2": '" " * int(width / 2)',
        },
        w=["10", "20", "24"],
    ),
    P(
        "int_division",
        """
def isPrime($n):
    for $i in <X>:
        if $n % $i == 0:
            return False
    return True

count = 0
for value in range(2, $lim):
    if isPrime(value):
        count += 1
print("primes:", count)
""",
        {
            "blank": "",
            "bad": "range(2, $n / 2)",
            "bad2": "range(2, ($n / 2 + 1))",
            "wrong": "range(2, ($n) / (2))",
            "wrong2": "range(2.0, $n / 2)",
            "good": "range(2, $n // 2 + 1)",
            "good2": "range(2, int($n / 2) + 1)",
            "good3": "range(2, $n)",
        },
        n=["n", "num", "candidate"],
        i=I,
        lim=["50", "200", "100"],
    ),
    P(
        "int_division",
        """
word = "$word"
<X>
print(first)
print(word[::-1])
""",
        {
            "blank": "first = word",
            "bad": "first = word[:len(word) / 2]",
            "bad2": "first = word[0:len(word) / 2]",
            "wrong": "first = word[:(len(word)) / 2]",
            "wrong2": "first = word[:len(word / 2)]",
            "good": "first = word[:len(word) // 2]",
            "good2": "first = word[:int(len(word) / 2)]",
        },
        word=["keyboard", "elephant", "notebook", "raincoat"],
    ),
    P(
        "int_division",
        """
import random

$lst = []
for $i in range(20):
    $lst.append(random.randint(1, 100))
pairs = 0
for $i in <X>:
    if $lst[$i] == $lst[-$i - 1]:
        pairs += 1
print("Pairs:", pairs)
""",
        {
            "blank": "range(5)",
            "bad": "range(len($lst) / 2)",
            "bad2": "range(0, len($lst) / 2)",
            "wrong": "range(len($lst) / 2.0)",
            "wrong2": "range(len($lst / 2))",
            "good": "range(len($lst) // 2)",
            "good2": "range(int(len($lst) / 2))",
        },
        lst=LST,
        i=I,
    ),
    P(
        "int_division",
        """
def binarySearch($lst, target):
    low = 0
    high = len($lst) - 1
    while low <= high:
        if $lst[<X>] == target:
            return True
        elif $lst[(low + high) // 2] < target:
            low = (low + high) // 2 + 1
        else:
            high = (low + high) // 2 - 1
    return False

print(binarySearch([1, 3, 5, 8, 13, 21], $t))
""",
        {
            "blank": "low",
            "bad": "(low + high) / 2",
            "bad2": "low + (high - low) / 2",
            "wrong": "(low + high) / int(2)",
            "good": "(low + high) // 2",
            "good2": "int((low + high) / 2)",
        },
        lst=LST,
        t=["8", "4", "21"],
    ),
    P(
        "int_division",
        """
import turtle_stub as turtle

size = $size
for side in <X>:
    print("forward", size)
    print("left", 90)
""".replace("import turtle_stub as turtle\n\n", ""),
        {
            "blank": "range(4)",
            "bad": "range(size / 10)",
            "bad2": "range((size / 10))",
            "wrong": "range(size / 10.0)",
            "good": "range(size // 10)",
            "good2": "range(int(size / 10))",
        },
        size=["40", "80", "60"],
    ),
]

SELF = [
    P(
        "self_confusion",
        """
class $Cls:
    def __init__(self, $attr):
        self.$attr = $attr

    def <X>:
        return <Y>

$obj = $Cls($val)
print($obj.show())
""",
        {
            "blank": ("show(self)", '""'),
            "bad": ("show()", "self.$attr"),
            "bad2": ("show()", "$attr"),
            "wrong": ("show($attr)", "$attr"),
            "wrong2": ("show()", "$Cls.$attr"),
            "good": ("show(self)", "self.$attr"),
        },
        Cls=["Dog", "Card", "Player", "Account", "Robot", "Song"],
        attr=["name", "size", "kind"],
        obj=["d", "thing", "mine", "first"],
        val=['"Rex"', "7", '"blue"'],
    ),
    P(
        "self_confusion",
        """
class Counter:
    def __init__(self):
        self.count = 0

    def <X>:
        <Y>

    def getCount(self):
        return self.count

c = Counter()
for $i in range($t):
    c.$m(<Z>)
print(c.getCount())
""",
        {
            "blank": ("$m(self)", "pass"),
            "bad": ("$m()", "self.count += 1"),
            "bad2": ("$m()", "count += 1"),
            "wrong": ("$m()", "self.count += 1", "self"),
            "wrong2": ("$m(count)", "count += 1"),
            "good": ("$m(self)", "self.count += 1"),
        },
        m=["increment", "add", "click", "step"],
        i=I,
        t=["3", "5", "10"],
    ),
    P(
        "self_confusion",
        """
class $Cls:
    def __init__(self, width, height):
        self.width = width
        self.height = height

    def area(self):
        return self.width * self.height

$obj = $Cls($a, 5)
print("Area:", <X>)
""",
        {
            "blank": "$obj.width",
            "bad": "$Cls.area()",
            "bad2": "$Cls.area( )",
            "wrong": "$Cls.area(self)",
            "wrong2": "$Cls.area",
            "good": "$obj.area()",
            "good2": "$Cls.area($obj)",
        },
        Cls=["Rectangle", "Box", "Screen"],
        obj=["r", "shape", "myBox"],
        a=["3", "12", "8"],
    ),
    P(
        "self_confusion",
        """
class BankAccount:
    def __init__(self, owner):
        self.owner = owner
        self.balance = 0

    def <X>:
        <Y>

    def report(self):
        print(self.owner, self.balance)

acct = BankAccount("$who")
acct.deposit($amt)
acct.report()
""",
        {
            "blank": ("deposit(self, amount)", "pass"),
            "bad": ("deposit(amount)", "self.balance += amount"),
            "bad2": ("deposit(amount)", "balance += amount"),
            "wrong": ("deposit(amount, balance)", "balance += amount"),
            "wrong2": ("deposit(amount)", "BankAccount.balance += amount"),
            "good": ("deposit(self, amount)", "self.balance += amount"),
        },
        who=["Ann", "Lee", "Sam"],
        amt=["50", "100", "20"],
    ),
    P(
        "self_confusion",
        """
import random

class Die:
    def __init__(self, sides):
        self.sides = sides
        self.value = 1

    def <X>:
        <Y>
        return self.value

    def isMax(self):
        return self.value == self.sides

die = Die($s)
for turn in range(4):
    print(die.roll())
""",
        {
            "blank": ("roll(self)", "pass"),
            "bad": ("roll()", "self.value = random.randint(1, self.sides)"),
            "wrong": ("roll(sides)", "self.value = random.randint(1, sides)"),
            "wrong2": ("roll()", "value = random.randint(1, sides)"),
            "good": ("roll(self)", "self.value = random.randint(1, self.sides)"),
        },
        s=["6", "8", "20"],
    ),
    P(
        "self_confusion",
        """
class $Cls:
    def __init__(self, title, pages):
        self.title = title
        self.pages = pages

    def __str__(self):
        return self.title

    def <X>:
        <Y>

def main():
    first = $Cls("Intro", $p)
    print(first)
    print(first.isLong())

main()
""",
        {
            "blank": ("isLong(self)", "return False"),
            "bad": ("isLong()", "return self.pages > 300"),
            "bad2": ("isLong()", "return pages > 300"),
            "wrong": ("isLong(pages)", "return pages > 300"),
            "wrong2": ("isLong()", "return $Cls.pages > 300"),
            "good": ("isLong(self)", "return self.pages > 300"),
        },
        Cls=["Book", "Magazine", "Novel"],
        p=["120", "350", "410"],
    ),
]

GLOB = [
    P(
        "global_local",
        """
$c = 0

def $f($n):
<Y>    result = 1
    for $i in range(1, $n):
        <X>
        result = result * $i
    return result

print($f($a))
print("loops:", $c)
""",
        {
            "blank": "pass",
            "bad": "$c += 1",
            "bad2": "$c = $c + 1",
            "wrong": ("$c += 1", "    $c = 0\n"),
            "wrong2": ("$c == $c + 1", ""),
            "look": ("$c += 1\n        print($c)", ""),
            "good": ("$c += 1", "    global $c\n"),
        },
        c=["count", "loops", "iterations", "steps"],
        f=["factorial", "work", "compute"],
        n=N,
        i=I,
        a=["5", "8"],
    ),
    P(
        "global_local",
        """
import random

$v = 0

def playRound():
<Y>    roll = random.randint(1, 6)
    if roll >= 1:
        <X>

for game in range($g):
    playRound()
<Z>print("$msg", $v)
""",
        {
            "blank": "pass",
            "bad": "$v += 1",
            "bad2": "$v = $v + 1",
            "wrong": ("$v = 0\n        $v += 1",),
            "wrong2": ("$v = 1",),
            "wrong3": ("$v = 0\n        $v += 1\n        return $v",),
            "look": ("$v = 1\n        print($v)",),
            "good": ("$v += 1", "    global $v\n"),
        },
        v=["wins", "score", "points", "tally"],
        g=["10", "100", "5"],
        msg=["Wins:", "Score is", "Total"],
    ),
    P(
        "global_local",
        """
$v = "$old"

def change():
<Y>    <X>

print("before:", $v)
change()
<Z>print("after:", $v)
""",
        {
            "blank": "pass",
            "bad": '$v = "$new"',
            "wrong": '$v == "$new"',
            "wrong2": '$v = "$new"\n    return $v',
            "look": '$v = "$new"\n    print($v)',
            "wrong3": ('$v = "$new"', "", "change()\n"),
            "good": ('$v = "$new"', "    global $v\n"),
        },
        v=["color", "mode", "message", "player"],
        old=["red", "start"],
        new=["blue", "stop"],
    ),
    P(
        "global_local",
        """
balance = $a

def withdraw(amount):
<Y>    if amount < $a:
        <X>

withdraw($w)
withdraw(5)
<Z>print("Balance:", balance)
""",
        {
            "blank": "pass",
            "bad": "balance -= amount",
            "bad2": "balance = balance - amount",
            "wrong": ("balance -= amount", "    balance = 0\n"),
            "wrong2": ("balance = $a - amount",),
            "look": ("balance = $a - amount\n        print(balance)",),
            "good": ("balance -= amount", "    global balance\n"),
        },
        a=["100", "250"],
        w=["20", "35"],
    ),
    P(
        "global_local",
        """
highest = 0

def readScores():
<Y>    <X>
    print("loaded")

readScores()
<Z>print(highest)
""",
        {
            "blank": "pass",
            "bad": "highest = $h",
            "wrong": "highest = $h\n    return highest",
            "wrong2": ("highest = $h", "", "highest\n"),
            "look": "highest = $h\n    print(highest)",
            "good": ("highest = $h", "    global highest\n"),
            "bad2": ("highest = int($h)",),
        },
        h=["98", "77"],
    ),
    P(
        "global_local",
        """
$lst = [3, 8, 1, 9]
biggest = 0

def findBiggest():
<Y>    for $i in $lst:
        if $i > biggest:
            <X>

findBiggest()
print("Biggest:", biggest)
""",
        {
            "blank": "pass",
            "bad": "biggest = $i",
            "wrong": ("biggest = $i", "    biggest = 0\n"),
            "wrong2": ("biggest == $i",),
            "look": ("biggest = $i\n            print(biggest)",),
            "good": ("biggest = $i", "    global biggest\n"),
        },
        lst=LST,
        i=["item", "v", "x"],
    ),
]

IND = [
    P(
        "indentation_scope",
        """
$c = 0
number = 1
while number < $lim:
    if number % 7 == 0:
        print(number)
<X>    number += 1
print("found", $c)
""",
        {
            "blank": "",
            "bad": "    break\n",
            "bad2": "        break\n        $c += 1\n",
            "wrong": "        $c += 1\n        break\n",
            "wrong2": "            break\n",
            "wrong3": "break\n",
            "good": "        $c += 1\n        if $c == 3:\n            break\n",
        },
        c=["count", "found", "hits"],
        lim=["100", "60"],
    ),
    P(
        "indentation_scope",
        """
def $f($n):
    total = 0
    for $i in range(1, $n):
        if $n % $i == 0:
            total += $i
<X>
print($f($a))
""",
        {
            "blank": "",
            "bad": "        return total\n",
            "wrong": "            return total\n",
            "wrong2": "return total\n",
            "wrong3": "      return total\n",
            "good": "    return total\n",
        },
        f=["sumFactors", "addUp", "divisorSum"],
        n=N,
        i=I,
        a=["6", "28", "12"],
    ),
    P(
        "indentation_scope",
        """
def contains($lst, target):
    for $i in $lst:
        if $i == target:
            return True
<X>
print(contains([4, 8, 15], $t))
""",
        {
            "blank": "",
            "bad": "        return False\n",
            "bad2": "        else:\n            return False\n",
            "wrong": "            return False\n",
            "wrong2": "return False\n",
            "good": "    return False\n",
        },
        lst=LST,
        i=["item", "x", "v"],
        t=["8", "15"],
    ),
    P(
        "indentation_scope",
        """
def greet(name):
    message = "Hello " + name
    return message
<X>
greet("$who")
""",
        {
            "blank": "",
            "bad": "    print(message)\n",
            "bad2": '    print("done", message)\n',
            "wrong": "print(message)\n",
            "wrong2": "        print(message)\n",
            "good": 'print(greet("$who"))\n',
        },
        who=["Ann", "Lee"],
    ),
    P(
        "indentation_scope",
        """
guesses = ["3", "9", "$g"]
for guess in guesses:
    if guess == "$g":
        print("Correct!")
<X>    else:
        print("Try again")
print("Game over")
""",
        {
            "blank": "",
            "bad": '        break\n        print("You win")\n',
            "wrong": "    break\n",
            "wrong2": 'break\n        print("You win")\n',
            "wrong3": '            break\n        print("You win")\n',
            "bad2": '        break\n        print("You win", guess)\n',
            "good": '        print("You win")\n        break\n',
        },
        g=["7", "5"],
    ),
    P(
        "indentation_scope",
        """
$lst = [5, 12, 7, 20]
total = 0
for $i in $lst:
    total += $i
<X>
print("Average:", total / len($lst))
""",
        {
            "blank": "",
            "bad": '    print("Total:", total)\n    break\n',
            "wrong": 'print("Total:", total)\n    break\n',
            "wrong2": "break\n",
            "wrong3": '        print("Total:", total)\n    break\n',
            "bad2": "    break\n",
            "good": 'print("Total:", total)\n',
        },
        lst=LST,
        i=I,
    ),
    P(
        "indentation_scope",
        """
def isPrime($n):
    for $i in range(2, $n):
        if $n % $i == 0:
            return False
<X>
for value in range(2, $lim):
    if isPrime(value):
        print(value, end=" ")
""",
        {
            "blank": "",
            "bad": "        return True\n",
            "bad2": "        else:\n            return True\n",
            "wrong": "            return True\n",
            "wrong2": "return True\n",
            "good": "    return True\n",
        },
        n=N,
        i=I,
        lim=["20", "40"],
    ),
]

IDENT = [
    P(
        "identity_literal",
        """
answers = ["no", "$yes", "no"]
for answer in answers:
    if <X>:
        print("Continue")
    else:
        print("Stop")
""",
        {
            "blank": "answer",
            "bad": 'answer is "$yes"',
            "bad2": 'answer.lower() is "$yes"',
            "wrong": 'answer is not "no"',
            "wrong2": 'answer is ("$yes")',
            "good": 'answer == "$yes"',
        },
        yes=["yes", "y", "again"],
    ),
    P(
        "identity_literal",
        """
$c = 0
n = 1
while n < 5000:
    if n % 3 == 0:
        $c += 1
    if <X>:
        print("reached", n)
        break
    n += 1
print($c)
""",
        {
            "blank": "False",
            "bad": "$c is $t",
            "wrong": "$c is not $t",
            "wrong2": "int($c) is $t",
            "bad2": "($c is $t)",
            "good": "$c == $t",
        },
        c=["count", "hits", "total"],
        t=["500", "1000", "300"],
    ),
    P(
        "identity_literal",
        """
word = "le" + "vel"
back = word[::-1]
size = len(word)
if <X>:
    print("five letters")
else:
    print("other")
print(back)
""",
        {
            "blank": "size",
            "bad": "size is 5",
            "bad2": "len(back) is 5",
            "wrong": "size is not 5",
            "good": "size == 5",
            "good2": "len(word) == 5",
        },
    ),
    P(
        "identity_literal",
        """
def grade(points):
    letter = "ABCDF"[min(4, (100 - points) // 10)]
    if <X>:
        return "Great"
    return "Keep going"

for p in [95, 72, $p]:
    print(p, grade(p))
""",
        {
            "blank": "points",
            "bad": 'letter is "A"',
            "bad2": 'letter is "A" or letter is "B"',
            "wrong": 'letter is not "F"',
            "good": 'letter == "A"',
            "good2": 'letter == "A" or letter == "B"',
        },
        p=["88", "91"],
    ),
]

# Text without its quotes parses as a comparison with ``is``.
IDENT += [
    P(
        "identity_literal",
        """
$v = $a
if $v > 2:
    <X>
print("end")
""",
        {
            "blank": "pass",
            "bad": "print(This is $a)",
            "bad2": "print(Answer is $a)",
            "wrong": "print('This is $a)",
            "good": 'print("This is $a")',
            "good2": 'print("This is", $v)',
        },
        never=True,
        v=["x", "result", "age"],
        a=["3", "12", "7"],
    ),
]

MUT = [
    P(
        "mutable_default",
        """
def addItem(item, <X>:
    <Y>
    return $lst

print(addItem("a"<Z>))
print(addItem("b"))
print(addItem("c"))
""",
        {
            "blank": ("$lst)", "$lst = [item]"),
            "bad": ("$lst=[])", "$lst.append(item)"),
            "bad2": ("$lst=list())", "$lst.append(item)"),
            "look": ("$lst=[])", "print($lst)\n    $lst.append(item)"),
            "wrong": ("$lst=[])", "$lst.append(item)", ", []"),
            "good": ("$lst=None)", "if $lst is None:\n        $lst = []\n    $lst.append(item)"),
        },
        lst=["basket", "result", "bag", "names"],
    ),
    P(
        "mutable_default",
        """
def countLetters(word, <X>:
    for ch in word:
        <Y>
    return counts

print(countLetters("$a"))
print(countLetters("$b"))
""",
        {
            "blank": ("counts)", "pass"),
            "bad": ("counts={})", "counts[ch] = counts.get(ch, 0) + 1"),
            "bad2": ("counts=dict())", "counts[ch] = counts.get(ch, 0) + 1"),
            "look": ("counts={})", "print(counts)\n        counts[ch] = counts.get(ch, 0) + 1"),
            "good": (
                "counts=None)",
                "counts = counts or {}\n        counts[ch] = counts.get(ch, 0) + 1",
            ),
        },
        a=["apple", "hello"],
        b=["pear", "tree"],
    ),
    P(
        "mutable_default",
        """
def evens(limit, <X>:
    for $i in range(limit):
        if $i % 2 == 0:
            <Y>
    return found

for size in [4, 6, $s]:
    print(size, evens(size))
""",
        {
            "blank": ("found)", "pass"),
            "bad": ("found=[])", "found.append($i)"),
            "look": ("found=[])", "found.append($i)\n            print(len(found))"),
            "wrong": ("found=[0])", "found.append($i)"),
            "good": ("found=None)", "found = (found or []) + [$i]"),
        },
        i=I,
        s=["8", "3"],
    ),
]

ALIAS = [
    P(
        "aliasing",
        """
$lst = [3, 1, 2]
<X>
<Y>
print("original", $lst)
print("backup", backup)
""",
        {
            "blank": ("backup = []", "pass"),
            "bad": ("backup = $lst", "$lst.append(9)"),
            "bad2": ("backup = $lst", "$lst.sort()"),
            "look": ("backup = $lst\nprint(backup)", "$lst.append(9)"),
            "wrong": ("backup = ($lst)", "$lst.append(9)"),
            "good": ("backup = $lst[:]", "$lst.append(9)"),
            "good2": ("backup = $lst.copy()", "$lst.append(9)"),
        },
        lst=LST,
    ),
    P(
        "aliasing",
        """
start = {"a": 1, "b": 2}
<X>
<Y>
print(start)
print(copy)
""",
        {
            "blank": ("copy = {}", "pass"),
            "bad": ("copy = start", 'copy["a"] = $z'),
            "look": ("copy = start\nprint(copy is start)", 'copy["a"] = $z'),
            "wrong": ("copy = (start)", 'copy["a"] = $z'),
            "good": ("copy = dict(start)", 'copy["a"] = $z'),
            "good2": ("copy = start.copy()", 'copy["a"] = $z'),
        },
        z=["99", "5"],
    ),
]

PROGRAMS = {p[0].detector: p for p in (INT, SELF, GLOB, IND, IDENT, MUT, ALIAS)}
