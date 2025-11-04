case $@ in
    lint|l)
        flake8 .
        ;;
    lint-in-place|lip)
        autopep8 --in-place --aggressive -r .
        ;;
    ngrok-start|ns)
        ngrok http http://localhost:5000
        ;;
  *)
    # echo "Command \"$@\" doesn't exist. Typo?"
    ;;
esac
