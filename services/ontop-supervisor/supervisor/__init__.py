"""The supervisor of an Ontop container (skeleton).

It is the only listener of the container. In this skeleton it answers its health
paths, starts no Java, and answers every query path with 503 "no_build".
"""
